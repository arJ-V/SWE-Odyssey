package delivery

import (
	"context"
	"errors"
	"fmt"
	"os"
	"testing"
)

func TestClassify(t *testing.T) {
	cases := []struct {
		r    Result
		want Class
	}{
		{Result{Status: 200}, OK},
		{Result{Status: 204}, OK},
		{Result{Status: 299}, OK},
		{Result{Status: 301}, ServerError},
		{Result{Status: 400}, ClientError},
		{Result{Status: 404}, ClientError},
		{Result{Status: 410}, ClientError},
		{Result{Status: 422}, ClientError},
		{Result{Status: 408}, Timeout},
		{Result{Status: 429}, RateLimited},
		{Result{Status: 500}, ServerError},
		{Result{Status: 503}, ServerError},
		{Result{Err: errors.New("connection refused")}, TransportError},
		{Result{Err: fmt.Errorf("post: %w", context.DeadlineExceeded)}, Timeout},
		{Result{Err: os.ErrDeadlineExceeded}, Timeout},
	}
	for _, c := range cases {
		got := Classify(c.r)
		if got.Class != c.want {
			t.Errorf("%+v: %s, want %s", c.r, got.Class, c.want)
		}
		if c.r.Err == nil && got.Status != c.r.Status {
			t.Errorf("%+v: status %d", c.r, got.Status)
		}
	}
}

func TestPermanentIsClientErrorOnly(t *testing.T) {
	for _, c := range []Class{OK, RateLimited, ServerError, TransportError, Timeout} {
		if (Outcome{Class: c}).Permanent() {
			t.Errorf("%s is permanent", c)
		}
	}
	if !(Outcome{Class: ClientError}).Permanent() {
		t.Error("a client error is permanent")
	}
}

func TestCountsAgainstFollowsTheSet(t *testing.T) {
	tripOn := map[string]bool{"server_error": true, "timeout": true}
	if !(Outcome{Class: ServerError}).CountsAgainst(tripOn) || (Outcome{Class: ClientError}).CountsAgainst(tripOn) {
		t.Fatal("counts against what the set names, and nothing else")
	}
	if (Outcome{Class: ServerError}).CountsAgainst(nil) {
		t.Fatal("an empty set counts nothing")
	}
}

func TestKnownClass(t *testing.T) {
	for _, c := range []string{"ok", "client_error", "rate_limited", "server_error", "transport_error", "timeout"} {
		if !KnownClass(c) {
			t.Errorf("%s unknown", c)
		}
	}
	for _, c := range []string{"", "OK", "skipped", "error"} {
		if KnownClass(c) {
			t.Errorf("%q known", c)
		}
	}
}
