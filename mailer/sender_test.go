package main

import (
	"bufio"
	"context"
	"crypto/tls"
	"errors"
	"fmt"
	"io"
	"mime"
	"mime/quotedprintable"
	"net"
	"net/http"
	"net/http/httptest"
	"net/mail"
	"strings"
	"testing"
	"time"
)

// serve runs a mail server for one connection. Replies are looked up by command;
// the ones not given succeed. It returns a sender for it, and the email it gets.
func serve(t *testing.T, replies map[string]string) (SMTPSender, <-chan string) {
	https := httptest.NewTLSServer(nil) // only for its certificate
	t.Cleanup(https.Close)
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { listener.Close() })
	received := make(chan string, 1)
	go func() {
		conn, err := listener.Accept()
		if err != nil {
			return
		}
		defer func() { conn.Close() }()
		reader := bufio.NewReader(conn)
		fmt.Fprint(conn, "220 ready\r\n")
		for {
			line, err := reader.ReadString('\n')
			if err != nil {
				return
			}
			command, _, _ := strings.Cut(strings.TrimSpace(line), " ")
			reply, custom := replies[command]
			if !custom {
				reply = map[string]string{
					"EHLO": "250-hello\r\n250-STARTTLS\r\n250 AUTH PLAIN", "DATA": "354 go on",
					"STARTTLS": "220 go on", "AUTH": "235 welcome", "QUIT": "221 bye",
				}[command]
				if reply == "" {
					reply = "250 ok"
				}
			}
			fmt.Fprint(conn, reply+"\r\n")
			if custom {
				continue
			}
			switch command {
			case "STARTTLS":
				conn = tls.Server(conn, &tls.Config{Certificates: https.TLS.Certificates})
				reader = bufio.NewReader(conn)
			case "DATA":
				var email strings.Builder
				for line, _ := reader.ReadString('\n'); line != ".\r\n" && line != ""; line, _ = reader.ReadString('\n') {
					email.WriteString(line)
				}
				received <- email.String()
				fmt.Fprint(conn, "250 queued\r\n")
			}
		}
	}()
	host, port, _ := net.SplitHostPort(listener.Addr().String())
	return SMTPSender{
		Host: host, Port: port, User: "user", Password: "secret",
		From: &mail.Address{Name: "Tracker", Address: "no-reply@example.com"}, Timeout: 5 * time.Second,
		RootCAs: https.Client().Transport.(*http.Transport).TLSClientConfig.RootCAs,
	}, received
}

var email = Message{ID: "some-id", To: "ana@example.com", Subject: "Café", Text: "Hé.\n.dot\nhttps://x.example/#token=a=b\n"}

func TestSendsAnEncryptedEmail(t *testing.T) {
	sender, received := serve(t, nil)
	if err := sender.Send(context.Background(), email); err != nil {
		t.Fatal(err)
	}
	parsed, err := mail.ReadMessage(strings.NewReader(<-received))
	if err != nil {
		t.Fatal(err)
	}
	subject, _ := new(mime.WordDecoder).DecodeHeader(parsed.Header.Get("Subject"))
	if subject != email.Subject || parsed.Header.Get("Message-ID") != "<some-id@example.com>" {
		t.Errorf("unexpected headers: %v", parsed.Header)
	}
	text, _ := io.ReadAll(quotedprintable.NewReader(parsed.Body))
	got := strings.ReplaceAll(strings.ReplaceAll(string(text), "\r\n", "\n"), "\n..", "\n.")
	if got != email.Text {
		t.Errorf("got %q", got)
	}
}

func TestTellsRejectedEmailsFromProblemsThatMayPass(t *testing.T) {
	for name, test := range map[string]struct {
		command, reply string
		rejected       bool
	}{
		"unknown recipient":       {"RCPT", "550 no such user", true},
		"mailbox busy":            {"RCPT", "450 try later", false},
		"wrong password":          {"AUTH", "535 bad credentials", false},
		"sender not set up":       {"MAIL", "550 unverified sender", false},
		"content refused":         {"DATA", "554 spam", true},
		"encryption not on offer": {"STARTTLS", "502 not implemented", false},
	} {
		t.Run(name, func(t *testing.T) {
			sender, _ := serve(t, map[string]string{test.command: test.reply})
			err := sender.Send(context.Background(), email)
			if err == nil || errors.Is(err, errRejected) != test.rejected {
				t.Errorf("got %v", err)
			}
		})
	}
}

func TestRefusesAnUntrustedCertificate(t *testing.T) {
	sender, _ := serve(t, nil)
	sender.RootCAs = nil
	if err := sender.Send(context.Background(), email); err == nil {
		t.Error("sent anyway")
	}
}

func TestNeedsAMailServerUnlessPrintingIsAllowed(t *testing.T) {
	settings := map[string]string{}
	env := func(name string) string { return settings[name] }
	if _, err := newSender(env); err == nil {
		t.Error("started without EMAIL_HOST")
	}
	settings["EMAIL_CONSOLE"] = "1"
	if sender, err := newSender(env); err != nil {
		t.Errorf("got %v, %v", sender, err)
	}
	settings["EMAIL_HOST"] = "mail.example.com"
	if _, err := newSender(env); err == nil {
		t.Error("started without a sender address")
	}
}
