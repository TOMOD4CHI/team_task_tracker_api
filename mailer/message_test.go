package main

import (
	"errors"
	"os"
	"strings"
	"testing"
)

func example(t *testing.T) string {
	t.Helper()
	raw, err := os.ReadFile("testdata/email.v1.json")
	if err != nil {
		t.Fatal(err)
	}
	return string(raw)
}

func TestParsesTheExampleSharedWithDjango(t *testing.T) {
	m, err := parseMessage(example(t))
	if err != nil {
		t.Fatal(err)
	}
	if m.To != "ana@example.com" || m.Subject == "" || m.ExpiresAt.Year() != 2030 {
		t.Errorf("unexpected message: %+v", m)
	}
}

func TestRejectsUnusableMessages(t *testing.T) {
	for name, change := range map[string][2]string{
		"no id":             {`"0b8f7c1e-52a4-4a4c-9a55-3f1d7a1f6c11"`, `""`},
		"no expiry":         {`"expires_at"`, `"other"`},
		"injected header":   {"Confirm your", `Hi\r\nBcc: all@example.com`},
		"injected address":  {"ana@example.com", `ana@example.com\r\nBcc: b@example.com`},
		"several addresses": {"ana@example.com", "ana@example.com, bob@example.com"},
		"not JSON":          {"{", ""},
	} {
		t.Run(name, func(t *testing.T) {
			raw := strings.Replace(example(t), change[0], change[1], 1)
			if _, err := parseMessage(raw); err == nil {
				t.Error("accepted")
			}
		})
	}
	_, err := parseMessage(strings.Replace(example(t), `"version": 1`, `"version": 2`, 1))
	if !errors.Is(err, errUnsupportedVersion) {
		t.Errorf("got %v", err)
	}
}
