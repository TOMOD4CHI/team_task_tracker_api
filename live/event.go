package main

import (
	"encoding/json"
	"errors"
	"fmt"
)

// supportedVersion is the message format this service understands. Django writes
// it in notifications/events.py, and testdata/event.v1.json is the shared example.
const supportedVersion = 1

// Event is a change in a project, and who may see it.
type Event struct {
	Version int   `json:"version"`
	Project int64 `json:"project"`
	// Readers holds the SHA-256 of every token that gives access to the project.
	Readers []string `json:"readers"`
	// Payload goes to the clients as it is.
	Payload json.RawMessage `json:"event"`
}

func parseEvent(raw string) (Event, error) {
	var e Event
	if err := json.Unmarshal([]byte(raw), &e); err != nil {
		return e, fmt.Errorf("invalid JSON: %w", err)
	}
	if e.Version != supportedVersion {
		return e, fmt.Errorf("unsupported message version %d", e.Version)
	}
	if e.Project == 0 || e.Readers == nil || len(e.Payload) == 0 {
		return e, errors.New("project, readers and event are required")
	}
	return e, nil
}
