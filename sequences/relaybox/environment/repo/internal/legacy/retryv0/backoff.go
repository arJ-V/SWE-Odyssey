// Package retryv0 is relay v0's retry schedule, from before retry tiers (ADR 0006, "History"):
// exponential from 15 s, doubling, capped at 6 h, with the cap applied at every step so it can
// never overflow. Deliveries are no longer scheduled with it; `relayctl deliveries requeue-dead`
// still uses it to spread requeued dead deliveries out.
package retryv0

import "time"

const (
	base     = 15 * time.Second
	ceiling  = 6 * time.Hour
	attempts = 12
)

// Backoff is the delay before attempt n+1.
func Backoff(n int) time.Duration {
	d := base
	for i := 1; i < n; i++ {
		d *= 2
		if d >= ceiling {
			return ceiling
		}
	}
	return d
}

// MaxAttempts is how many attempts v0 made before giving up.
func MaxAttempts() int { return attempts }
