package importer

import (
	"testing"
	"time"
)

var t0 = time.Date(2026, 3, 1, 14, 0, 0, 0, time.UTC)

func TestRefillCapsAtBurst(t *testing.T) {
	p := Pacing{Rate: 100, Burst: 1000}
	if got := p.refill(0, t0, t0.Add(3*time.Second)); got != 300 {
		t.Fatalf("after 3 s: %v", got)
	}
	if got := p.refill(900, t0, t0.Add(time.Minute)); got != 1000 {
		t.Fatalf("capped: %v", got)
	}
	if got := p.refill(50, t0, t0.Add(-time.Second)); got != 50 {
		t.Fatalf("a clock that went back refills nothing: %v", got)
	}
}

func TestTakeWithinBudget(t *testing.T) {
	p := Pacing{Rate: 100, Burst: 1000}
	left, wait := p.take(1000, t0, t0, 500)
	if left != 500 || wait != 0 {
		t.Fatalf("left %v wait %v", left, wait)
	}
}

func TestTakeOverBudgetSaysHowLong(t *testing.T) {
	p := Pacing{Rate: 200, Burst: 2000}
	left, wait := p.take(100, t0, t0, 500)
	if left != 100 {
		t.Fatalf("a refused batch must not spend tokens: left %v", left)
	}
	if wait != 2*time.Second {
		t.Fatalf("400 missing at 200/s: wait %v", wait)
	}
	// Half a second later 100 more have come in: 300 missing, 1.5 s.
	if _, wait := p.take(100, t0, t0.Add(500*time.Millisecond), 500); wait != 1500*time.Millisecond {
		t.Fatalf("wait %v", wait)
	}
}

func TestDrainingTheBucketPacesALargeImport(t *testing.T) {
	p := Pacing{Rate: 200, Burst: 2000}
	tokens, at := p.Burst, t0
	now := t0
	batches := 0
	for sent := 0; sent < 5000; {
		left, wait := p.take(tokens, at, now, 500)
		if wait > 0 {
			now = now.Add(wait)
			continue
		}
		tokens, at = left, now
		sent += 500
		batches++
	}
	// 2,000 at once, then 3,000 at 200/s: 15 s.
	if elapsed := now.Sub(t0); elapsed != 15*time.Second {
		t.Fatalf("5,000 events took %v of pacing, want 15s", elapsed)
	}
	if batches != 10 {
		t.Fatalf("%d batches", batches)
	}
}

func TestValidBatchSizes(t *testing.T) {
	p := Pacing{Rate: 10, Burst: 400}
	if p.valid(500) {
		t.Error("a batch larger than the burst can never pass")
	}
	if !p.valid(400) {
		t.Error("a batch the size of the burst can pass")
	}
	if (Pacing{Rate: 0, Burst: 1000}).valid(1) {
		t.Error("a zero rate never refills")
	}
}
