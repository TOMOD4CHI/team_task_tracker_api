package main

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
	"github.com/coder/websocket"
	"github.com/redis/go-redis/v9"
)

// fixture runs the whole service against a stand-in for Django, where the tokens
// ana and bob give access to project 1.
type fixture struct {
	t     *testing.T
	redis *miniredis.Miniredis
	// busiest is the most access checks Django has handled at once.
	busiest *atomic.Int32
	hub     *Hub
	url     string
}

func setup(t *testing.T) *fixture {
	var running, busiest atomic.Int32
	api := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		now := running.Add(1)
		defer running.Add(-1)
		for most := busiest.Load(); now > most && !busiest.CompareAndSwap(most, now); most = busiest.Load() {
		}
		time.Sleep(5 * time.Millisecond)
		forwarded := r.Header.Get("X-Forwarded-Proto") == "https" &&
			r.Header.Get("X-Forwarded-For") == "9.9.9.9" && r.Host == "tracker.example"
		status := http.StatusNotFound
		switch token := strings.TrimPrefix(r.Header.Get("Authorization"), "Token "); {
		case !forwarded:
			status = http.StatusBadRequest
		case token == "broken":
			status = http.StatusInternalServerError
		case token == "busy":
			status = http.StatusTooManyRequests
		case token == "redirected":
			w.Header().Set("Location", "/elsewhere")
			status = http.StatusMovedPermanently
		case r.URL.Path == "/api/projects/1/" && (token == "ana" || token == "bob"):
			status = http.StatusOK
		}
		w.WriteHeader(status)
	}))
	t.Cleanup(api.Close)
	f := &fixture{t: t, busiest: &busiest, redis: miniredis.RunT(t), hub: newHub()}
	client := redis.NewClient(&redis.Options{Addr: f.redis.Addr()})
	ctx, stop := context.WithCancel(context.Background())
	stopped := make(chan struct{})
	go func() { defer close(stopped); subscribe(ctx, client, f.hub, 50*time.Millisecond) }()
	service := &Server{Hub: f.hub, API: api.URL, HTTP: apiClient(), PingEvery: 20 * time.Millisecond, Checks: make(chan struct{}, 2)}
	server := httptest.NewServer(service.Handler())
	f.url = server.URL
	t.Cleanup(func() { stop(); <-stopped; client.Close(); server.Close() })
	f.waitOpen(true)
	return f
}

func (f *fixture) waitOpen(open bool) {
	f.t.Helper()
	for range 500 {
		f.hub.mu.Lock()
		now := f.hub.open
		f.hub.mu.Unlock()
		if now == open {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	f.t.Fatalf("hub never became open=%v", open)
}

func (f *fixture) dial(path string, subprotocols ...string) (*websocket.Conn, int) {
	f.t.Helper()
	conn, response, err := websocket.Dial(f.t.Context(), f.url+path, &websocket.DialOptions{
		Subprotocols: subprotocols, Host: "tracker.example",
		HTTPHeader: http.Header{"X-Forwarded-For": {"9.9.9.9"}, "Origin": {"https://app.example"}},
	})
	if response == nil {
		f.t.Fatal(err)
	}
	if err == nil {
		f.t.Cleanup(func() { conn.CloseNow() })
	}
	return conn, response.StatusCode
}

func (f *fixture) connect(token string) *websocket.Conn {
	f.t.Helper()
	conn, status := f.dial("/ws/projects/1/", "token", token)
	if status != http.StatusSwitchingProtocols || conn.Subprotocol() != "token" {
		f.t.Fatalf("got status %d", status)
	}
	return conn
}

func (f *fixture) publish(project int, payload string, tokens ...string) {
	readers := []string{}
	for _, token := range tokens {
		readers = append(readers, `"`+digest(token)+`"`)
	}
	f.redis.Publish(channel, fmt.Sprintf(
		`{"version":1,"project":%d,"readers":[%s],"event":%s}`, project, strings.Join(readers, ","), payload,
	))
}

func read(t *testing.T, conn *websocket.Conn) (string, error) {
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	_, message, err := conn.Read(ctx)
	return string(message), err
}

func expect(t *testing.T, conn *websocket.Conn, want string) {
	t.Helper()
	if got, err := read(t, conn); err != nil || got != want {
		t.Fatalf("got %q, %v; want %q", got, err, want)
	}
}

func expectClosed(t *testing.T, conn *websocket.Conn, code websocket.StatusCode) {
	t.Helper()
	if got, err := read(t, conn); websocket.CloseStatus(err) != code {
		t.Fatalf("got %q, %v; want close code %d", got, err, code)
	}
}

func TestParsesTheExampleSharedWithDjango(t *testing.T) {
	raw, err := os.ReadFile("testdata/event.v1.json")
	if err != nil {
		t.Fatal(err)
	}
	event, err := parseEvent(string(raw))
	if err != nil || event.Project != 1 || event.Readers[0] != digest("test") {
		t.Errorf("got %+v, %v", event, err)
	}
	for _, change := range [][2]string{
		{`"version": 1`, `"version": 2`}, {`"readers"`, `"other"`}, {`"project": 1`, `"project": 0`}, {"{", ""},
	} {
		if _, err := parseEvent(strings.Replace(string(raw), change[0], change[1], 1)); err == nil {
			t.Errorf("accepted %s", change[1])
		}
	}
}

func TestMembersGetTheirProjectsEventsInOrder(t *testing.T) {
	f := setup(t)
	ana, bob := f.connect("ana"), f.connect("bob")
	f.publish(2, `"other project"`, "ana", "bob")
	f.redis.Publish(channel, "nonsense")
	f.publish(1, `{"n":1}`, "ana", "bob")
	f.publish(1, `{"n":2}`, "ana", "bob")
	for _, conn := range []*websocket.Conn{ana, bob} {
		expect(t, conn, `{"n":1}`)
		expect(t, conn, `{"n":2}`)
	}
}

func TestLosingAccessClosesTheConnectionInsteadOfSending(t *testing.T) {
	f := setup(t)
	ana, bob := f.connect("ana"), f.connect("bob")
	f.publish(1, `"secret"`, "ana")
	expect(t, ana, `"secret"`)
	expectClosed(t, bob, statusAccessLost)
}

func TestRefusesConnections(t *testing.T) {
	f := setup(t)
	for name, test := range map[string]struct {
		path         string
		subprotocols []string
		status       int
	}{
		"no token":           {"/ws/projects/1/", nil, 403},
		"only the marker":    {"/ws/projects/1/", []string{"token"}, 403},
		"token on its own":   {"/ws/projects/1/", []string{"ana"}, 403},
		"wrong token":        {"/ws/projects/1/", []string{"token", "eve"}, 403},
		"other project":      {"/ws/projects/2/", []string{"token", "ana"}, 403},
		"not a number":       {"/ws/projects/x/", []string{"token", "ana"}, 403},
		"over the limit":     {"/ws/projects/1/", []string{"token", "busy"}, 429},
		"Django fails":       {"/ws/projects/1/", []string{"token", "broken"}, 503},
		"Django redirects":   {"/ws/projects/1/", []string{"token", "redirected"}, 503},
		"some other address": {"/ws/", []string{"token", "ana"}, 404},
	} {
		t.Run(name, func(t *testing.T) {
			if _, status := f.dial(test.path, test.subprotocols...); status != test.status {
				t.Errorf("got %d, want %d", status, test.status)
			}
		})
	}
	f.hub.mu.Lock()
	defer f.hub.mu.Unlock()
	if len(f.hub.clients) != 0 {
		t.Error("refused clients are still in the hub")
	}
}

func TestLosingRedisMakesClientsReconnect(t *testing.T) {
	f := setup(t)
	conn := f.connect("ana")
	f.redis.Close()
	expectClosed(t, conn, websocket.StatusServiceRestart)
	if _, status := f.dial("/ws/projects/1/", "token", "ana"); status != 503 {
		t.Errorf("connected without Redis: %d", status)
	}
	if err := f.redis.Restart(); err != nil {
		t.Fatal(err)
	}
	f.waitOpen(true)
	conn = f.connect("ana")
	f.publish(1, `"back"`, "ana")
	expect(t, conn, `"back"`)
}

func TestQuietPeriodsKeepConnectionsOpen(t *testing.T) {
	f := setup(t)
	conn := f.connect("ana")
	received := make(chan error, 1)
	go func() { _, err := read(t, conn); received <- err }()
	time.Sleep(400 * time.Millisecond) // several pings, to both Redis and the client
	f.publish(1, `"finally"`, "ana")
	if err := <-received; err != nil {
		t.Fatal(err)
	}
}

func TestReconnectingTogetherDoesNotOverloadDjango(t *testing.T) {
	f := setup(t)
	var all sync.WaitGroup
	for range 20 {
		all.Go(func() {
			if _, status := f.dial("/ws/projects/1/", "token", "ana"); status != http.StatusSwitchingProtocols {
				t.Errorf("got status %d", status)
			}
		})
	}
	all.Wait()
	if most := f.busiest.Load(); most != 2 {
		t.Errorf("%d checks at once, want 2", most)
	}
}

func TestIncomingMessagesAreIgnored(t *testing.T) {
	f := setup(t)
	conn := f.connect("ana")
	for range 3 {
		if err := conn.Write(t.Context(), websocket.MessageText, []byte("hello")); err != nil {
			t.Fatal(err)
		}
	}
	f.publish(1, `"still here"`, "ana")
	expect(t, conn, `"still here"`)
}

func TestSlowClientsAreDroppedWithoutHoldingUpOthers(t *testing.T) {
	hub := newHub()
	hub.Open()
	slow, fast := hub.Join(1, "slow"), hub.Join(1, "fast")
	event := Event{Project: 1, Readers: []string{"slow", "fast"}, Payload: []byte("1")}
	for range cap(slow.events) + 1 {
		hub.Send(event)
		<-fast.events
	}
	select {
	case <-slow.closed:
	default:
		t.Error("the slow client is still connected")
	}
	select {
	case <-fast.closed:
		t.Error("the fast client was disconnected")
	default:
	}
}

func TestClientsThatLeaveAreForgotten(t *testing.T) {
	f := setup(t)
	f.connect("ana").Close(websocket.StatusNormalClosure, "")
	for range 500 {
		f.hub.mu.Lock()
		left := len(f.hub.clients)
		f.hub.mu.Unlock()
		if left == 0 {
			return
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Error("still in the hub")
}
