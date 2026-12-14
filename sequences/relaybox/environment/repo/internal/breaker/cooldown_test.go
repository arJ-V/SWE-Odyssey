package breaker

import (
	"testing"
	"time"
)

func TestCooldownDoublesUpToTheCap(t *testing.T) {
	if Cooldown(1) != CooldownBase {
		t.Fatalf("first open: %v", Cooldown(1))
	}
	prev := Cooldown(1)
	for n := 2; n <= 12; n++ {
		d := Cooldown(n)
		if d < prev {
			t.Fatalf("open %d: %v shorter than open %d's %v", n, d, n-1, prev)
		}
		if d > CooldownCap {
			t.Fatalf("open %d: %v over the cap", n, d)
		}
		prev = d
	}
	if Cooldown(50) != CooldownCap {
		t.Fatalf("a long streak sits at the cap: %v", Cooldown(50))
	}
	if Cooldown(0) != CooldownBase {
		t.Fatalf("no open yet: %v", Cooldown(0))
	}
}

func TestTimingsAreTheDocumentedOnes(t *testing.T) {
	// docs/adr/0004-circuit-breaker.md: 30 s, doubled for every consecutive open, at most 10 min.
	if CooldownBase != 30*time.Second || CooldownCap != 10*time.Minute {
		t.Fatalf("base %v, cap %v", CooldownBase, CooldownCap)
	}
}
