package main

import (
	"sync"

	"github.com/coder/websocket"
)

// Client is one connection, seen from the hub.
type Client struct {
	project int64
	reader  string // SHA-256 of the token
	events  chan []byte
	// closed is closed after reason and code are set.
	closed chan struct{}
	code   websocket.StatusCode
	reason string
}

// Hub knows who is connected. While it isn't open, events could be missed, so
// nobody may connect.
type Hub struct {
	mu      sync.Mutex
	open    bool
	clients map[int64]map[*Client]struct{}
}

func newHub() *Hub {
	return &Hub{clients: map[int64]map[*Client]struct{}{}}
}

func (h *Hub) Open() {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.open = true
}

// Close disconnects everyone. Clients reconnect, and reload what they missed.
func (h *Hub) Close(code websocket.StatusCode, reason string) {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.open = false
	for _, clients := range h.clients {
		for client := range clients {
			h.drop(client, code, reason)
		}
	}
}

// Join returns nil if the hub isn't open.
func (h *Hub) Join(project int64, reader string) *Client {
	h.mu.Lock()
	defer h.mu.Unlock()
	if !h.open {
		return nil
	}
	client := &Client{
		project: project, reader: reader,
		events: make(chan []byte, 64), closed: make(chan struct{}),
	}
	if h.clients[project] == nil {
		h.clients[project] = map[*Client]struct{}{}
	}
	h.clients[project][client] = struct{}{}
	return client
}

func (h *Hub) Leave(client *Client) {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.drop(client, websocket.StatusNormalClosure, "")
}

// Send never waits for a client: one that falls too far behind is disconnected.
func (h *Hub) Send(e Event) {
	readers := make(map[string]struct{}, len(e.Readers))
	for _, reader := range e.Readers {
		readers[reader] = struct{}{}
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	for client := range h.clients[e.Project] {
		if _, allowed := readers[client.reader]; !allowed {
			h.drop(client, statusAccessLost, "access lost")
			continue
		}
		select {
		case client.events <- e.Payload:
		default:
			h.drop(client, websocket.StatusTryAgainLater, "too slow")
		}
	}
}

// drop needs the lock. Dropping a client again does nothing.
func (h *Hub) drop(client *Client, code websocket.StatusCode, reason string) {
	clients := h.clients[client.project]
	if _, present := clients[client]; !present {
		return
	}
	delete(clients, client)
	if len(clients) == 0 {
		delete(h.clients, client.project)
	}
	client.code, client.reason = code, reason
	close(client.closed)
}
