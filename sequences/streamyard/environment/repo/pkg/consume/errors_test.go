package consume

import (
	"context"
	"errors"
	"fmt"
	"testing"
	"time"

	"streamyard/pkg/dlq"
)

func TestPermanentCarriesItsReasonAndCause(t *testing.T) {
	cause := errors.New("store 9 is not in the directory")
	err := Permanent(dlq.ReasonInvalid, cause)
	pe, ok := AsPermanent(err)
	if !ok {
		t.Fatal("AsPermanent(Permanent(...)) = false")
	}
	if pe.Reason != dlq.ReasonInvalid || pe.Err != cause {
		t.Errorf("got reason %q cause %v", pe.Reason, pe.Err)
	}
	if !errors.Is(err, cause) {
		t.Error("errors.Is(Permanent(r, cause), cause) = false: the cause must stay in the chain")
	}
	if err.Error() != "invalid: store 9 is not in the directory" {
		t.Errorf("Error() = %q", err.Error())
	}
}

func TestPermanentWithoutACauseUsesTheReason(t *testing.T) {
	err := Permanent(dlq.ReasonLate, nil)
	pe, ok := AsPermanent(err)
	if !ok || pe.Err == nil {
		t.Fatalf("Permanent(late, nil) = %v, want a permanent error with a non-nil cause", err)
	}
	if pe.Err.Error() != dlq.ReasonLate {
		t.Errorf("cause %q, want %q", pe.Err, dlq.ReasonLate)
	}
}

func TestAsPermanentFindsAWrappedPermanentError(t *testing.T) {
	inner := Permanent(dlq.ReasonUndecodable, errors.New("bad header"))
	wrapped := fmt.Errorf("handling payments.v1/3@1200: %w", inner)
	pe, ok := AsPermanent(wrapped)
	if !ok || pe.Reason != dlq.ReasonUndecodable {
		t.Fatalf("AsPermanent(wrapped) = %v, %v", pe, ok)
	}
}

func TestAsPermanentOfAPlainErrorIsFalse(t *testing.T) {
	for _, err := range []error{
		errors.New("connection refused"),
		context.DeadlineExceeded,
		fmt.Errorf("insert: %w", context.Canceled),
		nil,
	} {
		if _, ok := AsPermanent(err); ok {
			t.Errorf("AsPermanent(%v) = true, want false (handler errors are transient unless marked)", err)
		}
	}
}

func TestBackoffDoublesFromMinAndStopsAtMax(t *testing.T) {
	min, max := 200*time.Millisecond, 30*time.Second
	want := []time.Duration{
		200 * time.Millisecond, 400 * time.Millisecond, 800 * time.Millisecond, 1600 * time.Millisecond,
		3200 * time.Millisecond, 6400 * time.Millisecond, 12800 * time.Millisecond, 25600 * time.Millisecond,
		30 * time.Second, 30 * time.Second,
	}
	for i, w := range want {
		if got := backoff(min, max, i+1); got != w {
			t.Errorf("backoff(attempt %d) = %s, want %s", i+1, got, w)
		}
	}
	if got := backoff(min, max, 1000); got != max {
		t.Errorf("backoff(attempt 1000) = %s, want the cap %s", got, max)
	}
}

func TestBackoffWithMinAboveMaxIsMax(t *testing.T) {
	if got := backoff(time.Minute, time.Second, 1); got != time.Second {
		t.Errorf("backoff(min 1m, max 1s) = %s, want 1s", got)
	}
}

func TestConfigDefaults(t *testing.T) {
	var c Config
	c.defaults()
	checks := []struct {
		name      string
		got, want any
	}{
		{"MaxPollRecords", c.MaxPollRecords, 2000},
		{"QueueHigh", c.QueueHigh, 5000},
		{"CommitInterval", c.CommitInterval, time.Second},
		{"RetryMin", c.RetryMin, 200 * time.Millisecond},
		{"RetryMax", c.RetryMax, 30 * time.Second},
		{"RevokeGrace", c.RevokeGrace, 10 * time.Second},
	}
	for _, ch := range checks {
		if ch.got != ch.want {
			t.Errorf("default %s = %v, want %v", ch.name, ch.got, ch.want)
		}
	}
	if c.Log == nil {
		t.Error("default Log is nil")
	}
	if c.Start != Earliest {
		t.Errorf("default Start = %v, want Earliest", c.Start)
	}
}

func TestConfigDefaultsKeepWhatIsSet(t *testing.T) {
	c := Config{MaxPollRecords: 10, QueueHigh: 30, CommitInterval: 3 * time.Second, RetryMin: time.Millisecond,
		RetryMax: time.Second, RevokeGrace: time.Minute}
	c.defaults()
	if c.MaxPollRecords != 10 || c.QueueHigh != 30 || c.CommitInterval != 3*time.Second || c.RetryMin != time.Millisecond ||
		c.RetryMax != time.Second || c.RevokeGrace != time.Minute {
		t.Errorf("defaults() overwrote set values: %+v", c)
	}
}

func TestTopicPartitionString(t *testing.T) {
	if got := (tp{"orders.v2", 4}).String(); got != "orders.v2/4" {
		t.Errorf("tp.String() = %q", got)
	}
}
