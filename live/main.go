// The live service streams the changes that Django publishes in Redis to browsers
// and other clients, over WebSockets.
package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/coder/websocket"
	"github.com/redis/go-redis/v9"
)

func main() {
	if err := run(); err != nil {
		slog.Error("live service stopped", "error", err)
		os.Exit(1)
	}
}

func run() error {
	options, err := redis.ParseURL(os.Getenv("REDIS_URL"))
	if err != nil {
		return fmt.Errorf("REDIS_URL: %w", err)
	}
	api := strings.TrimRight(os.Getenv("API_URL"), "/")
	if api == "" {
		return errors.New("set API_URL to the address of the Django app")
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	client := redis.NewClient(options)
	defer client.Close()
	hub := newHub()
	go subscribe(ctx, client, hub, 15*time.Second)

	service := &Server{
		Hub: hub, API: api, HTTP: apiClient(),
		PingEvery: 30 * time.Second, Checks: make(chan struct{}, 10),
	}
	server := &http.Server{
		Addr: ":8001", Handler: service.Handler(), ReadHeaderTimeout: 10 * time.Second,
	}
	failed := make(chan error, 1)
	go func() { failed <- server.ListenAndServe() }()
	select {
	case err := <-failed:
		return err
	case <-ctx.Done():
	}
	// Shutdown doesn't know about WebSockets, so they are closed separately.
	deadline, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	hub.Close(websocket.StatusGoingAway, "restarting")
	err = server.Shutdown(deadline)
	done := make(chan struct{})
	go func() { service.Connections.Wait(); close(done) }()
	select {
	case <-done:
	case <-deadline.Done():
	}
	return err
}

func apiClient() *http.Client {
	return &http.Client{
		Timeout: 10 * time.Second,
		// A redirect means a wrong setting. Following it could leak the token.
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
}
