package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/coder/websocket"
)

// statusAccessLost tells a client that the user logged out or left the project.
const statusAccessLost websocket.StatusCode = 4403

const writeTimeout = 10 * time.Second

// Server streams each project's events to its members.
type Server struct {
	Hub *Hub
	// API is the address of the Django app, which decides who has access.
	API       string
	HTTP      *http.Client
	PingEvery time.Duration
	// Checks limits how many access checks run at once. After a restart everyone
	// reconnects together, which could use up the database's connections.
	Checks chan struct{}
	// Connections counts the open ones, for a clean shutdown.
	Connections sync.WaitGroup
}

func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /ws/projects/{id}/{$}", s.stream)
	return mux
}

func (s *Server) stream(w http.ResponseWriter, r *http.Request) {
	s.Connections.Add(1)
	defer s.Connections.Done()

	project, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	token := tokenFrom(r)
	if err != nil || token == "" {
		http.Error(w, "Forbidden", http.StatusForbidden)
		return
	}
	// Joining before checking access, so no event slips through in between.
	client := s.Hub.Join(project, digest(token))
	if client == nil {
		http.Error(w, "Try again later", http.StatusServiceUnavailable)
		return
	}
	defer s.Hub.Leave(client)
	if status := s.checkAccess(r, project, token); status != http.StatusOK {
		http.Error(w, http.StatusText(status), status)
		return
	}
	conn, err := websocket.Accept(w, r, &websocket.AcceptOptions{
		Subprotocols: []string{"token"},
		// Any website may connect. It needs a token, and browsers don't add that
		// by themselves the way they add cookies.
		InsecureSkipVerify: true,
	})
	if err != nil {
		return // Accept has already replied
	}
	defer conn.CloseNow()
	s.deliver(conn, client)
}

func (s *Server) deliver(conn *websocket.Conn, client *Client) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go func() {
		// Incoming messages are ignored, but reading is what notices a client
		// that has left, and handles its replies to pings.
		defer cancel()
		conn.SetReadLimit(4096)
		for {
			_, message, err := conn.Reader(ctx)
			if err != nil {
				return
			}
			if _, err := io.Copy(io.Discard, message); err != nil {
				return
			}
		}
	}()
	ping := time.NewTicker(s.PingEvery)
	defer ping.Stop()
	for {
		var err error
		select {
		case <-ctx.Done():
			return
		case <-client.closed:
			conn.Close(client.code, client.reason)
			return
		case event := <-client.events:
			err = withTimeout(ctx, func(ctx context.Context) error {
				return conn.Write(ctx, websocket.MessageText, event)
			})
		case <-ping.C:
			err = withTimeout(ctx, conn.Ping)
		}
		if err != nil {
			return
		}
	}
}

func withTimeout(ctx context.Context, do func(context.Context) error) error {
	ctx, cancel := context.WithTimeout(ctx, writeTimeout)
	defer cancel()
	return do(ctx)
}

// checkAccess asks Django for the project as the user, and returns the status to
// reply with.
func (s *Server) checkAccess(r *http.Request, project int64, token string) int {
	select {
	case s.Checks <- struct{}{}:
		defer func() { <-s.Checks }()
	case <-r.Context().Done():
		return http.StatusServiceUnavailable
	}
	url := fmt.Sprintf("%s/api/projects/%d/", s.API, project)
	request, err := http.NewRequestWithContext(r.Context(), http.MethodGet, url, nil)
	if err != nil {
		slog.Error("could not check access", "error", err)
		return http.StatusServiceUnavailable
	}
	// What the reverse proxy would send, had the client asked Django itself.
	request.Host = r.Host
	request.Header.Set("X-Forwarded-Proto", "https")
	request.Header["X-Forwarded-For"] = r.Header["X-Forwarded-For"]
	request.Header.Set("Authorization", "Token "+token)
	response, err := s.HTTP.Do(request)
	if err != nil {
		slog.Error("could not check access", "error", err)
		return http.StatusServiceUnavailable
	}
	defer response.Body.Close()
	switch status := response.StatusCode; {
	case status == http.StatusOK || status == http.StatusTooManyRequests:
		return status
	case status >= 400 && status < 500:
		return http.StatusForbidden
	default:
		slog.Error("could not check access", "status", status)
		return http.StatusServiceUnavailable
	}
}

// tokenFrom reads the token from the subprotocols. Browsers can't set headers on
// a WebSocket, and tokens in URLs end up in logs.
func tokenFrom(r *http.Request) string {
	offered := strings.Split(strings.Join(r.Header.Values("Sec-WebSocket-Protocol"), ","), ",")
	if len(offered) != 2 || strings.TrimSpace(offered[0]) != "token" {
		return ""
	}
	return strings.TrimSpace(offered[1])
}

func digest(token string) string {
	sum := sha256.Sum256([]byte(token))
	return hex.EncodeToString(sum[:])
}
