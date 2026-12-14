package replayjobs

import (
	"reflect"
	"strings"
	"testing"
	"time"
)

var now = time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC)

func spec() Spec {
	return Spec{TenantID: "t-acme", EndpointID: "ep-1", From: now.Add(-6 * time.Hour), To: now, Reason: "case 1234"}
}

func TestValidateDefaultsToARedrive(t *testing.T) {
	s, err := Validate(spec(), now)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(s.States, []string{"dead"}) {
		t.Fatalf("states %v, want [dead]", s.States)
	}
}

func TestValidateStates(t *testing.T) {
	s := spec()
	s.States = []string{"Succeeded", "dead", "succeeded"}
	got, err := Validate(s, now)
	if err != nil || !reflect.DeepEqual(got.States, []string{"dead", "succeeded"}) {
		t.Fatalf("got %v, %v", got.States, err)
	}
	for _, bad := range []string{"pending", "in_flight", "held", "scheduled", "skipped"} {
		s.States = []string{bad}
		if _, err := Validate(s, now); err == nil {
			t.Errorf("state %s accepted: a delivery on its way must not be sent twice", bad)
		}
	}
}

func TestValidateWindow(t *testing.T) {
	cases := map[string]func(*Spec){
		"no target":      func(s *Spec) { s.EndpointID = "" },
		"reversed":       func(s *Spec) { s.From, s.To = s.To, s.From },
		"empty":          func(s *Spec) { s.From = s.To },
		"too long":       func(s *Spec) { s.From = s.To.Add(-MaxWindow - time.Second) },
		"in the future":  func(s *Spec) { s.From, s.To = now.Add(time.Hour), now.Add(2*time.Hour) },
		"without reason": func(s *Spec) { s.Reason = "  " },
	}
	for name, mutate := range cases {
		s := spec()
		mutate(&s)
		if _, err := Validate(s, now); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
	s := spec()
	s.From = s.To.Add(-MaxWindow)
	if _, err := Validate(s, now); err != nil {
		t.Errorf("a window of exactly %v: %v", MaxWindow, err)
	}
}

func TestOpen(t *testing.T) {
	for status, open := range map[string]bool{Pending: true, Running: true, Finished: false, Cancelled: false, Failed: false} {
		if (Job{Status: status}).Open() != open {
			t.Errorf("%s: open %v", status, !open)
		}
	}
}

func TestMatchSQLExcludesHandledDeliveries(t *testing.T) {
	if !strings.Contains(matchSQL, "replay_job_items") || !strings.Contains(matchSQL, "ORDER BY d.seq") {
		t.Fatal("the match query must skip handled deliveries and go in delivery order")
	}
}
