package main

import (
	"context"
	"errors"
	"log/slog"
	"net"
	"time"

	"github.com/coder/websocket"
	"github.com/redis/go-redis/v9"
)

const channel = "live-updates" // written by notifications/events.py

// subscribe passes events from Redis to the hub until the context is cancelled.
//
// Redis doesn't repeat what was published while we weren't listening. So when the
// connection drops, clients are disconnected as well: they'd otherwise keep
// showing old data without knowing.
func subscribe(ctx context.Context, client *redis.Client, hub *Hub, idle time.Duration) {
	for ctx.Err() == nil {
		err := listen(ctx, client, hub, idle)
		if ctx.Err() != nil {
			return
		}
		slog.Error("lost Redis, retrying", "error", err)
		hub.Close(websocket.StatusServiceRestart, "reconnect")
		select {
		case <-ctx.Done():
		case <-time.After(time.Second):
		}
	}
}

func listen(ctx context.Context, client *redis.Client, hub *Hub, idle time.Duration) error {
	subscription := client.Subscribe(ctx, channel)
	defer subscription.Close()
	defer context.AfterFunc(ctx, func() { subscription.Close() })()
	pinged := false
	for {
		message, err := subscription.ReceiveTimeout(ctx, idle)
		var timeout net.Error
		if errors.As(err, &timeout) && timeout.Timeout() && !pinged {
			// Quiet, or gone? A reply arrives as the next message.
			if err := subscription.Ping(ctx); err != nil {
				return err
			}
			pinged = true
			continue
		}
		if err != nil {
			return err
		}
		pinged = false
		switch message := message.(type) {
		case *redis.Subscription:
			slog.Info("listening for events")
			hub.Open()
		case *redis.Message:
			event, err := parseEvent(message.Payload)
			if err != nil {
				slog.Error("dropped an event", "error", err)
				continue
			}
			hub.Send(event)
		}
	}
}
