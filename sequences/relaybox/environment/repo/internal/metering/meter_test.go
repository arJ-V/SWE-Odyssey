package metering

import (
	"encoding/json"
	"errors"
	"testing"
	"time"
)

func TestDayIsUTCMidnight(t *testing.T) {
	loc := time.FixedZone("UTC+9", 9*3600)
	got := Day(time.Date(2026, 3, 2, 3, 30, 0, 0, loc)) // 2026-03-01T18:30Z
	if !got.Equal(time.Date(2026, 3, 1, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("got %v", got)
	}
}

func TestAddCountsByKind(t *testing.T) {
	var c Counted
	for _, k := range []string{"first", "first", "retry", "replay", "release", "probe", "something_new"} {
		c.add(k, 10)
	}
	if c.FirstAttempts != 2 || c.Retries != 1 || c.Replays != 1 || c.Releases != 1 || c.Probes != 1 || c.Other != 1 {
		t.Fatalf("counted %+v", c)
	}
	if c.Total() != 7 || c.PayloadBytes != 70 {
		t.Fatalf("total %d, bytes %d", c.Total(), c.PayloadBytes)
	}
}

func TestRange(t *testing.T) {
	today := time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC)
	from, to, err := Range("", "", today)
	if err != nil || !to.Equal(Day(today)) || to.Sub(from) != 29*24*time.Hour {
		t.Fatalf("default: %v..%v, %v", from, to, err)
	}
	from, to, err = Range("", "2026-02-10", today)
	if err != nil || from.Format("2006-01-02") != "2026-01-12" || to.Format("2006-01-02") != "2026-02-10" {
		t.Fatalf("to only: %v..%v, %v", from, to, err)
	}
	if _, _, err := Range("2026-03-02", "2026-03-01", today); !errors.Is(err, ErrRange) {
		t.Errorf("reversed: %v", err)
	}
	if _, _, err := Range("2025-01-01", "2026-01-01", today); !errors.Is(err, ErrRange) {
		t.Errorf("a year: %v", err)
	}
	if _, _, err := Range("2026-3-1", "", today); err == nil {
		t.Error("a malformed day was accepted")
	}
}

func TestDocumentIsStable(t *testing.T) {
	day := time.Date(2026, 3, 1, 0, 0, 0, 0, time.UTC)
	a := []UsageDay{{Counted: Counted{Tenant: "t-b", FirstAttempts: 3}}, {Counted: Counted{Tenant: "t-a", Retries: 2, Releases: 1}}}
	b := []UsageDay{a[1], a[0]}
	_, rawA, sumA := buildDocument(day, a)
	_, rawB, sumB := buildDocument(day, b)
	if sumA != sumB || string(rawA) != string(rawB) {
		t.Fatal("the same day gave two documents")
	}
	var doc Document
	if err := json.Unmarshal(rawA, &doc); err != nil {
		t.Fatal(err)
	}
	if doc.Day != "2026-03-01" || len(doc.Tenants) != 2 || doc.Tenants[0].Tenant != "t-a" || doc.Tenants[0].Dispatches != 3 {
		t.Fatalf("document %+v", doc)
	}
	if doc.Totals["dispatches"] != 6 || doc.Totals["tenants"] != 2 {
		t.Fatalf("totals %v", doc.Totals)
	}
}

func TestBackoffCapsAtAnHour(t *testing.T) {
	if backoff(0) != time.Minute || backoff(1) != 2*time.Minute || backoff(10) != time.Hour {
		t.Fatalf("backoff %v %v %v", backoff(0), backoff(1), backoff(10))
	}
}

func TestTotals(t *testing.T) {
	days := []UsageDay{
		{Counted: Counted{Tenant: "t-a", FirstAttempts: 1, PayloadBytes: 5}},
		{Counted: Counted{Tenant: "t-a", Retries: 2, PayloadBytes: 5}},
		{Counted: Counted{Tenant: "t-b", Probes: 1}},
	}
	got := Totals(days)
	if got["t-a"].Total() != 3 || got["t-a"].PayloadBytes != 10 || got["t-b"].Total() != 1 {
		t.Fatalf("totals %+v", got)
	}
}
