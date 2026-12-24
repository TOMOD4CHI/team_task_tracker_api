package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/mail"
	"strings"
	"time"
)

// supportedVersion is the message format this service understands. Django writes
// it in outbox/emails.py, and testdata/email.v1.json is the shared example.
const supportedVersion = 1

var errUnsupportedVersion = errors.New("unsupported message version")

// Message is one email to send.
type Message struct {
	Version   int       `json:"version"`
	ID        string    `json:"id"`
	To        string    `json:"to"`
	Subject   string    `json:"subject"`
	Text      string    `json:"text"`
	ExpiresAt time.Time `json:"expires_at"`
}

func parseMessage(raw string) (Message, error) {
	var m Message
	if err := json.Unmarshal([]byte(raw), &m); err != nil {
		return m, fmt.Errorf("invalid JSON: %w", err)
	}
	if m.Version != supportedVersion {
		return m, fmt.Errorf("%w %d", errUnsupportedVersion, m.Version)
	}
	if m.ID == "" || m.Text == "" || m.ExpiresAt.IsZero() {
		return m, errors.New("id, text and expires_at are required")
	}
	// A line break here could add headers of someone else's choosing.
	if strings.ContainsAny(m.ID+m.To+m.Subject, "\r\n") {
		return m, errors.New("line break in a header")
	}
	if address, err := mail.ParseAddress(m.To); err != nil || address.Address != m.To {
		return m, errors.New("invalid recipient")
	}
	return m, nil
}
