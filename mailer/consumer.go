package main

import (
	"context"
	"errors"
	"log/slog"
	"strings"
	"time"

	"github.com/redis/go-redis/v9"
)

const (
	stream = "emails" // written by outbox/relay.py
	group  = "mailer"
	// How long to remember what was sent. Longer than any email stays valid.
	sentTTL = 48 * time.Hour
)

// Consumer sends the emails in the stream. Several can run at once: Redis gives
// each email to one of them, and lets another take over if that one stops.
type Consumer struct {
	Redis      *redis.Client
	Sender     Sender
	Name       string
	RetryAfter time.Duration
	Block      time.Duration
	Now        func() time.Time
}

// Run works until the context is cancelled.
func (c Consumer) Run(ctx context.Context) {
	for ctx.Err() == nil {
		if err := c.Step(ctx); err != nil && ctx.Err() == nil {
			slog.Error("could not read emails, retrying", "error", err)
			select {
			case <-ctx.Done():
			case <-time.After(2 * time.Second):
			}
		}
	}
}

// Step handles one email due for another try, if any, and one new one.
//
// Taking one at a time matters: an email waiting its turn here would look
// abandoned, and another mailer would send it too.
func (c Consumer) Step(ctx context.Context) error {
	err := c.Redis.XGroupCreateMkStream(ctx, stream, group, "0").Err()
	if err != nil && !strings.HasPrefix(err.Error(), "BUSYGROUP") {
		return err
	}
	retry, err := c.claim(ctx)
	if err != nil {
		return err
	}
	block := c.Block
	if len(retry) > 0 {
		if err := c.process(ctx, retry[0]); err != nil {
			return err
		}
		block = -1 // don't wait: more may be due
	}
	fresh, err := c.Redis.XReadGroup(ctx, &redis.XReadGroupArgs{
		Group: group, Consumer: c.Name, Streams: []string{stream, ">"},
		Count: 1, Block: block,
	}).Result()
	if errors.Is(err, redis.Nil) {
		return nil
	}
	if err != nil {
		return err
	}
	return c.process(ctx, fresh[0].Messages[0])
}

// claim takes over an email whose last attempt was over RetryAfter ago.
func (c Consumer) claim(ctx context.Context) ([]redis.XMessage, error) {
	start := "0-0"
	for {
		entries, next, err := c.Redis.XAutoClaim(ctx, &redis.XAutoClaimArgs{
			Stream: stream, Group: group, Consumer: c.Name,
			MinIdle: c.RetryAfter, Start: start, Count: 1,
		}).Result()
		// Redis looks at a few at a time, and says where to go on.
		if err != nil || len(entries) > 0 || next == "0-0" {
			return entries, err
		}
		start = next
	}
}

func (c Consumer) process(ctx context.Context, entry redis.XMessage) error {
	// Finish even when asked to stop: an email that was sent but not recorded as
	// such would be sent again.
	ctx = context.WithoutCancel(ctx)
	finished, err := c.handle(ctx, entry)
	if err != nil || !finished {
		return err // stays pending, and is claimed again after RetryAfter
	}
	// Deleted as well, because the text can contain a token.
	pipe := c.Redis.TxPipeline()
	pipe.XAck(ctx, stream, group, entry.ID)
	pipe.XDel(ctx, stream, entry.ID)
	_, err = pipe.Exec(ctx)
	return err
}

// handle reports whether the email is dealt with. The error is about Redis. Logs
// never include the text or the recipient.
func (c Consumer) handle(ctx context.Context, entry redis.XMessage) (bool, error) {
	raw, _ := entry.Values["message"].(string)
	m, err := parseMessage(raw)
	if errors.Is(err, errUnsupportedVersion) {
		slog.Error("update the mailer to send this email", "entry", entry.ID, "error", err)
		return false, nil
	}
	if err != nil {
		slog.Error("dropped a malformed email", "entry", entry.ID, "error", err)
		return true, nil
	}
	log := slog.With("id", m.ID)
	if !c.Now().Before(m.ExpiresAt) {
		log.Error("dropped an email that expired before it could be sent")
		return true, nil
	}
	sentKey := "mailer:sent:" + m.ID
	if sent, err := c.Redis.Exists(ctx, sentKey).Result(); err != nil {
		return false, err
	} else if sent > 0 {
		log.Info("skipped an email that was already sent")
		return true, nil
	}
	err = c.Sender.Send(ctx, m)
	if errors.Is(err, errRejected) {
		log.Error("dropped an email", "error", err)
		return true, nil
	}
	if err != nil {
		log.Warn("could not send an email, will retry", "error", err)
		return false, nil
	}
	log.Info("sent an email")
	return true, c.Redis.Set(ctx, sentKey, 1, sentTTL).Err()
}
