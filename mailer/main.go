// The mailer sends the emails that Django queues in a Redis stream.
package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/mail"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/redis/go-redis/v9"
)

const sendTimeout = 30 * time.Second

func main() {
	if err := run(); err != nil {
		slog.Error("mailer stopped", "error", err)
		os.Exit(1)
	}
}

func run() error {
	options, err := redis.ParseURL(os.Getenv("REDIS_URL"))
	if err != nil {
		return fmt.Errorf("REDIS_URL: %w", err)
	}
	sender, err := newSender(os.Getenv)
	if err != nil {
		return err
	}
	name, err := os.Hostname()
	if err != nil {
		return err
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	client := redis.NewClient(options)
	defer client.Close()
	slog.Info("mailer started")
	Consumer{
		Redis: client, Sender: sender, Name: name,
		// Well above the time one attempt can take, so nobody claims it midway.
		RetryAfter: 2 * sendTimeout, Block: 5 * time.Second, Now: time.Now,
	}.Run(ctx)
	return nil
}

func newSender(env func(string) string) (Sender, error) {
	if env("EMAIL_CONSOLE") == "1" && env("EMAIL_HOST") == "" {
		return ConsoleSender{Out: os.Stdout}, nil
	}
	if env("EMAIL_HOST") == "" {
		return nil, errors.New("set EMAIL_HOST; queued emails wait until then")
	}
	from, err := mail.ParseAddress(env("DEFAULT_FROM_EMAIL"))
	if err != nil {
		return nil, fmt.Errorf("DEFAULT_FROM_EMAIL: %w", err)
	}
	port := env("EMAIL_PORT")
	if port == "" {
		port = "587"
	}
	return SMTPSender{
		Host: env("EMAIL_HOST"), Port: port,
		User: env("EMAIL_HOST_USER"), Password: env("EMAIL_HOST_PASSWORD"),
		From: from, Timeout: sendTimeout,
	}, nil
}
