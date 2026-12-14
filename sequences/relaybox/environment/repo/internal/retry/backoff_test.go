package retry

import (
	"testing"
	"time"
)

var (
	standard = Tier{Name: "standard", Base: 10 * time.Second, Factor: 2, Cap: time.Hour, MaxAttempts: 15}
	patient  = Tier{Name: "patient", Base: 30 * time.Minute, Factor: 16, Cap: 24 * time.Hour, MaxAttempts: 15}
)

func TestDelayFollowsTheSchedule(t *testing.T) {
	cases := []struct {
		tier Tier
		n    int
		want time.Duration
	}{
		{standard, 1, 10 * time.Second},
		{standard, 2, 20 * time.Second},
		{standard, 3, 40 * time.Second},
		{standard, 4, 80 * time.Second},
		{standard, 5, 160 * time.Second},
		{standard, 6, 320 * time.Second},
		{patient, 1, 30 * time.Minute},
		{patient, 2, 8 * time.Hour},
		{patient, 3, 24 * time.Hour},
		{patient, 4, 24 * time.Hour},
		{patient, 5, 24 * time.Hour},
		{patient, 6, 24 * time.Hour},
	}
	for _, c := range cases {
		if got := Delay(c.tier, c.n, 1); got != c.want {
			t.Errorf("%s: delay after attempt %d = %s, want %s", c.tier.Name, c.n, got, c.want)
		}
	}
}

func TestJitterStaysWithinTenPercent(t *testing.T) {
	for i := 0; i < 1000; i++ {
		d := Delay(standard, 3, Jitter())
		if d < 36*time.Second || d > 44*time.Second {
			t.Fatalf("jittered delay %s outside [36s, 44s]", d)
		}
	}
}

func TestExhausted(t *testing.T) {
	if Exhausted(standard, 14) || !Exhausted(standard, 15) {
		t.Fatal("the 15th attempt is the standard tier's last")
	}
}
