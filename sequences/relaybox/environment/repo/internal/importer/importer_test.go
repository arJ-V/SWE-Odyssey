package importer

import (
	"errors"
	"strings"
	"testing"
	"time"
)

func batch(n int, at time.Time) []Event {
	out := make([]Event, n)
	for i := range out {
		out[i] = Event{Type: "order.created", Payload: `{"n": 1}`, OccurredAt: at}
	}
	return out
}

func TestValidateRequiresHistory(t *testing.T) {
	now := t0
	cases := []struct {
		name   string
		events []Event
		field  string
	}{
		{"empty", nil, "events"},
		{"too many", batch(MaxBatch+1, now), "events"},
		{"no occurred_at", []Event{{Type: "a.b"}}, "occurred_at"},
		{"future", []Event{{Type: "a.b", OccurredAt: now.Add(time.Minute)}}, "occurred_at"},
		{"bad type", []Event{{Type: "Order.Created", OccurredAt: now}}, "type"},
		{"bad json", []Event{{Type: "a.b", Payload: "{", OccurredAt: now}}, "payload_json"},
		{"too large", []Event{{Type: "a.b", Payload: `"` + strings.Repeat("x", MaxPayload) + `"`, OccurredAt: now}}, "payload_json"},
	}
	for _, c := range cases {
		err := Validate(c.events, now)
		var fe *FieldError
		if !errors.As(err, &fe) || fe.Field != c.field {
			t.Errorf("%s: got %v, want an error on %s", c.name, err, c.field)
		}
	}
	if err := Validate(batch(MaxBatch, now.Add(-24*time.Hour)), now); err != nil {
		t.Errorf("a full batch of yesterday's events: %v", err)
	}
	if err := Validate([]Event{{Type: "a.b", OccurredAt: now}}, now); err != nil {
		t.Errorf("an event at exactly now is history: %v", err)
	}
}

func TestFieldErrorNamesTheEvent(t *testing.T) {
	err := (&FieldError{Index: 3, Field: "type", Msg: "bad"}).Error()
	if err != "events[3].type: bad" {
		t.Errorf("got %q", err)
	}
	if err := (&FieldError{Index: -1, Field: "import_id", Msg: "bad"}).Error(); err != "import_id: bad" {
		t.Errorf("got %q", err)
	}
}

func TestImportIDs(t *testing.T) {
	id := NewImportID()
	if !importID.MatchString(id) || !strings.HasPrefix(id, "imp-") {
		t.Errorf("generated id %q", id)
	}
	for _, bad := range []string{"", "-x", "a b", strings.Repeat("a", 65)} {
		if importID.MatchString(bad) {
			t.Errorf("%q accepted", bad)
		}
	}
}

func TestIdle(t *testing.T) {
	i := Import{LastBatchAt: t0}
	if i.Idle(t0.Add(59 * time.Minute)) {
		t.Error("idle after 59 minutes")
	}
	if !i.Idle(t0.Add(time.Hour)) {
		t.Error("not idle after an hour")
	}
}
