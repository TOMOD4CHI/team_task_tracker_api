package main

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
	"github.com/redis/go-redis/v9"
)

type fakeSender struct {
	during func() // runs while sending
	err    error
	sent   []string
}

func (f *fakeSender) Send(_ context.Context, m Message) error {
	if f.during != nil {
		f.during()
	}
	if f.err == nil {
		f.sent = append(f.sent, m.ID)
	}
	return f.err
}

type fixture struct {
	Consumer
	t      *testing.T
	sender *fakeSender
}

func setup(t *testing.T) *fixture {
	client := redis.NewClient(&redis.Options{Addr: miniredis.RunT(t).Addr()})
	t.Cleanup(func() { client.Close() })
	sender := &fakeSender{}
	return &fixture{t: t, sender: sender, Consumer: Consumer{
		Redis: client, Sender: sender, Name: "one",
		RetryAfter: 0, Block: time.Millisecond, Now: time.Now,
	}}
}

func (f *fixture) add(raw string) {
	f.t.Helper()
	err := f.Redis.XAdd(context.Background(), &redis.XAddArgs{
		Stream: stream, Values: map[string]any{"message": raw},
	}).Err()
	if err != nil {
		f.t.Fatal(err)
	}
}

func (f *fixture) step() {
	f.t.Helper()
	if err := f.Step(context.Background()); err != nil {
		f.t.Fatal(err)
	}
}

// expect checks how many emails were sent, and how many are still in Redis.
func (f *fixture) expect(sent, waiting int) {
	f.t.Helper()
	length := f.Redis.XLen(context.Background(), stream).Val()
	if len(f.sender.sent) != sent || int(length) != waiting {
		f.t.Fatalf("sent %d, waiting %d; want %d and %d", len(f.sender.sent), length, sent, waiting)
	}
}

func TestSendsAndForgets(t *testing.T) {
	f := setup(t)
	f.add(example(t))
	f.step()
	f.expect(1, 0)
}

func TestSendsARepeatedEmailOnce(t *testing.T) {
	f := setup(t)
	f.add(example(t))
	f.add(example(t))
	f.step()
	f.step()
	f.expect(1, 0)
}

func TestRetriesUntilTheMailServerIsBack(t *testing.T) {
	f := setup(t)
	f.add(example(t))
	f.sender.err = errors.New("connection refused")
	f.step()
	f.step()
	f.expect(0, 1)
	f.sender.err = nil
	f.step()
	f.expect(1, 0)
}

func TestAnotherMailerTakesOver(t *testing.T) {
	f := setup(t)
	f.add(example(t))
	f.sender.err = errors.New("about to crash")
	f.step()
	f.sender.err = nil
	f.Name = "two"
	f.step()
	f.expect(1, 0)
}

func TestWaitsBeforeRetrying(t *testing.T) {
	f := setup(t)
	f.RetryAfter = time.Hour
	f.add(example(t))
	f.sender.err = errors.New("connection refused")
	f.step()
	f.sender.err = nil
	f.step()
	f.expect(0, 1)
}

func TestDropsWhatCanNeverBeSent(t *testing.T) {
	for name, prepare := range map[string]func(f *fixture){
		"rejected":  func(f *fixture) { f.sender.err = fmt.Errorf("%w: 550", errRejected); f.add(example(t)) },
		"malformed": func(f *fixture) { f.add("nonsense") },
		"expired": func(f *fixture) {
			f.Now = func() time.Time { return time.Date(2031, 1, 1, 0, 0, 0, 0, time.UTC) }
			f.add(example(t))
		},
	} {
		t.Run(name, func(t *testing.T) {
			f := setup(t)
			prepare(f)
			f.step()
			f.expect(0, 0)
		})
	}
}

func TestKeepsNewerFormatsForANewerMailer(t *testing.T) {
	f := setup(t)
	f.add(strings.Replace(example(t), `"version": 1`, `"version": 2`, 1))
	f.step()
	f.expect(0, 1)
}

func TestStoppingWhileSendingDoesNotSendAgain(t *testing.T) {
	f := setup(t)
	f.add(example(t))
	ctx, stop := context.WithCancel(context.Background())
	f.sender.during = stop
	if err := f.Step(ctx); err != nil {
		t.Fatal(err)
	}
	f.expect(1, 0)
}

func TestHoldsOneEmailAtATime(t *testing.T) {
	f := setup(t)
	f.sender.err = errors.New("connection refused")
	for n := range 3 {
		f.add(strings.Replace(example(t), "0b8f", fmt.Sprintf("%04d", n), 1))
		f.step()
	}
	f.sender.err = nil
	f.RetryAfter = 50 * time.Millisecond
	time.Sleep(2 * f.RetryAfter)
	other := f.Consumer
	other.Name = "two"
	f.sender.during = func() {
		f.sender.during = nil
		// Meanwhile, another mailer finds the ones this one isn't sending yet.
		for range 3 {
			if err := other.Step(context.Background()); err != nil {
				t.Error(err)
			}
		}
	}
	f.step()
	f.expect(3, 0)
}
