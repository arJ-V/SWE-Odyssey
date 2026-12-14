package main

import (
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestParseDuration(t *testing.T) {
	for in, want := range map[string]time.Duration{"6h": 6 * time.Hour, "2d": 48 * time.Hour, "1d12h": 36 * time.Hour,
		"90m": 90 * time.Minute} {
		if got, err := parseDuration(in); err != nil || got != want {
			t.Errorf("%s: %v, %v", in, got, err)
		}
	}
	if _, err := parseDuration("xd"); err == nil {
		t.Error("xd accepted")
	}
}

func TestSplitList(t *testing.T) {
	if got := splitList(" a, b,,c "); !reflect.DeepEqual(got, []string{"a", "b", "c"}) {
		t.Fatalf("%v", got)
	}
	if splitList("") != nil {
		t.Fatal("an empty list")
	}
}

func TestParseWhen(t *testing.T) {
	now := time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC)
	if got, _ := parseWhen("6h", now); !got.Equal(now.Add(-6 * time.Hour)) {
		t.Errorf("6h: %v", got)
	}
	if got, _ := parseWhen("2026-03-01T00:00:00Z", now); !got.Equal(time.Date(2026, 3, 1, 0, 0, 0, 0, time.UTC)) {
		t.Errorf("RFC 3339: %v", got)
	}
	if _, err := parseWhen("yesterday", now); err == nil {
		t.Error("yesterday accepted")
	}
}

func TestLeaseText(t *testing.T) {
	real := time.Date(2026, 3, 2, 9, 0, 0, 0, time.UTC)
	holder := "meter-1"
	renewed := real.Add(-time.Second)
	clock, raw := "09:00:02", "2026-03-02 09:00:02+00"
	ahead, behind := -2.0, 5.0
	if got := leaseText(nil, nil, nil, nil, nil, real); got != "free" {
		t.Errorf("free: %q", got)
	}
	if got := leaseText(&holder, &clock, &raw, &ahead, &renewed, real); !strings.Contains(got, "held by meter-1, lease until 09:00:02") {
		t.Errorf("held: %q", got)
	}
	if got := leaseText(&holder, &clock, &raw, &behind, &renewed, real); !strings.Contains(got, "lease ran out 5s ago") {
		t.Errorf("ran out: %q", got)
	}
	if got := leaseText(&holder, nil, nil, nil, nil, real); got != "held by meter-1 (no lease time)" {
		t.Errorf("no time: %q", got)
	}
	odd := "2027-01-01 00:00:00+00"
	if got := leaseText(&holder, nil, &odd, nil, nil, real); got != "held by meter-1, lease until "+odd {
		t.Errorf("shown as Postgres writes it: %q", got)
	}
}

func TestBytesHuman(t *testing.T) {
	for n, want := range map[int64]string{12: "12 B", 2048: "2.0 KiB", 5 << 20: "5.0 MiB", 3 << 30: "3.0 GiB"} {
		if got := bytesHuman(n); got != want {
			t.Errorf("%d: %q", n, got)
		}
	}
}
