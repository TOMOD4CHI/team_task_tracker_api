package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"fmt"
	"io"
	"mime"
	"mime/quotedprintable"
	"net"
	"net/mail"
	"net/smtp"
	"net/textproto"
	"strings"
	"time"
)

// errRejected means the mail server refused this particular email for good.
var errRejected = errors.New("rejected by the mail server")

// Sender delivers one email.
type Sender interface {
	Send(ctx context.Context, m Message) error
}

// SMTPSender sends through a mail server, always encrypted with STARTTLS.
type SMTPSender struct {
	Host, Port, User, Password string
	From                       *mail.Address
	Timeout                    time.Duration
	RootCAs                    *x509.CertPool // nil means the system's
}

func (s SMTPSender) Send(ctx context.Context, m Message) error {
	deadline := time.Now().Add(s.Timeout)
	dialer := net.Dialer{Deadline: deadline}
	conn, err := dialer.DialContext(ctx, "tcp", net.JoinHostPort(s.Host, s.Port))
	if err != nil {
		return err
	}
	defer conn.Close()
	if err := conn.SetDeadline(deadline); err != nil {
		return err
	}
	client, err := smtp.NewClient(conn, s.Host)
	if err != nil {
		return err
	}
	config := &tls.Config{ServerName: s.Host, RootCAs: s.RootCAs}
	// Fails if the server doesn't offer it, rather than sending tokens in the clear.
	if err := client.StartTLS(config); err != nil {
		return fmt.Errorf("STARTTLS: %w", err)
	}
	if s.User != "" {
		if err := client.Auth(smtp.PlainAuth("", s.User, s.Password, s.Host)); err != nil {
			return fmt.Errorf("login: %w", err)
		}
	}
	if err := client.Mail(s.From.Address); err != nil {
		return fmt.Errorf("sender: %w", err)
	}
	// From here on, a permanent error is about this email. Earlier ones are about
	// our own settings, which someone may still fix.
	if err := client.Rcpt(m.To); err != nil {
		return aboutEmail(err)
	}
	body, err := client.Data()
	if err != nil {
		return aboutEmail(err)
	}
	if _, err := body.Write(render(m, s.From, time.Now())); err != nil {
		return err
	}
	if err := body.Close(); err != nil {
		return aboutEmail(err)
	}
	client.Quit() // the server has accepted the email, so an error changes nothing
	return nil
}

func aboutEmail(err error) error {
	var reply *textproto.Error
	if errors.As(err, &reply) && reply.Code >= 500 {
		return fmt.Errorf("%w: %d", errRejected, reply.Code)
	}
	return err
}

func render(m Message, from *mail.Address, now time.Time) []byte {
	domain := from.Address[strings.LastIndex(from.Address, "@")+1:]
	var b bytes.Buffer
	for _, header := range [][2]string{
		{"From", from.String()},
		{"To", m.To},
		{"Subject", mime.QEncoding.Encode("utf-8", m.Subject)},
		{"Date", now.Format(time.RFC1123Z)},
		{"Message-ID", "<" + m.ID + "@" + domain + ">"},
		{"MIME-Version", "1.0"},
		{"Content-Type", "text/plain; charset=utf-8"},
		{"Content-Transfer-Encoding", "quoted-printable"},
	} {
		fmt.Fprintf(&b, "%s: %s\r\n", header[0], header[1])
	}
	b.WriteString("\r\n")
	text := quotedprintable.NewWriter(&b)
	io.WriteString(text, m.Text) // writing to a buffer can't fail
	text.Close()
	return b.Bytes()
}

// ConsoleSender prints emails instead of sending them, for development.
type ConsoleSender struct{ Out io.Writer }

func (s ConsoleSender) Send(_ context.Context, m Message) error {
	_, err := fmt.Fprintf(s.Out, "\n--- email to %s: %s ---\n%s---\n", m.To, m.Subject, m.Text)
	return err
}
