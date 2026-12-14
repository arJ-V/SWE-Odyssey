package auth

import (
	"testing"
	"time"
)

func TestUsageRecorderThrottlesPerKey(t *testing.T) {
	now := time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC)
	r := &UsageRecorder{now: func() time.Time { return now }, last: map[string]time.Time{}, queue: make(chan usage, 8)}
	r.Note("key-a", "Events.Ingest")
	r.Note("key-a", "Events.Ingest")
	r.Note("key-b", "Admin.GetDelivery")
	if got := len(r.queue); got != 2 {
		t.Fatalf("queued %d writes for two keys within a minute, want 2", got)
	}
	now = now.Add(usageEvery)
	r.Note("key-a", "Subscriptions.ListSubscriptions")
	if got := len(r.queue); got != 3 {
		t.Fatalf("queued %d writes after a minute, want 3", got)
	}
	<-r.queue
	<-r.queue
	if u := <-r.queue; u.key != "key-a" || u.method != "Subscriptions.ListSubscriptions" {
		t.Fatalf("last write %+v", u)
	}
}

func TestUsageRecorderNeverBlocks(t *testing.T) {
	fixed := time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC)
	r := &UsageRecorder{now: func() time.Time { return fixed }, last: map[string]time.Time{}, queue: make(chan usage, 1)}
	for i := 0; i < 10; i++ {
		r.Note(string(rune('a'+i)), "Events.Ingest")
	}
	if got := len(r.queue); got != 1 {
		t.Fatalf("queue holds %d, want the 1 it has room for", got)
	}
	var nilRecorder *UsageRecorder
	nilRecorder.Note("key-a", "Events.Ingest") // a server without a recorder
}

func TestNameStripsPackage(t *testing.T) {
	for in, want := range map[string]string{
		"/relay.v1.Events/Ingest":          "Events.Ingest",
		"/relay.v1.Console/CreateKey":      "Console.CreateKey",
		"/relay.v1.AuditExport/CreateSink": "AuditExport.CreateSink",
		"malformed":                        "malformed",
	} {
		if got := Name(in); got != want {
			t.Errorf("Name(%q) = %q, want %q", in, got, want)
		}
	}
}
