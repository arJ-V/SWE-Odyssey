package portal

import (
	"math"
	"sync"
	"time"
)

// Rate limits per key, in real time: the portal is a dashboard API, and a script hammering it
// with a key should slow down before it slows the database for everyone. Each process limits on
// its own; with N portal processes behind the balancer a key gets up to N times the rate.

// Limits are a token bucket per key.
type Limits struct {
	Rate  float64 // requests per second
	Burst float64
	// Idle is how long a key's bucket is kept after its last request.
	Idle time.Duration
}

// DefaultLimits are 20 requests per second per key, bursts of 60.
var DefaultLimits = Limits{Rate: 20, Burst: 60, Idle: 10 * time.Minute}

// Limiter limits requests per key.
type Limiter struct {
	limits  Limits
	mu      sync.Mutex
	buckets map[string]*bucket
	swept   time.Time
}

type bucket struct {
	tokens float64
	at     time.Time
}

// NewLimiter returns a limiter with limits l.
func NewLimiter(l Limits) *Limiter {
	return &Limiter{limits: l, buckets: map[string]*bucket{}}
}

// Allow takes one request for key at now. When the key is over its limit it returns how long until
// a request would pass.
func (l *Limiter) Allow(key string, now time.Time) (time.Duration, bool) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if now.Sub(l.swept) > l.limits.Idle {
		for k, b := range l.buckets {
			if now.Sub(b.at) > l.limits.Idle {
				delete(l.buckets, k)
			}
		}
		l.swept = now
	}
	b := l.buckets[key]
	if b == nil {
		b = &bucket{tokens: l.limits.Burst, at: now}
		l.buckets[key] = b
	}
	if now.After(b.at) {
		b.tokens = math.Min(l.limits.Burst, b.tokens+now.Sub(b.at).Seconds()*l.limits.Rate)
		b.at = now
	}
	if b.tokens >= 1 {
		b.tokens--
		return 0, true
	}
	if l.limits.Rate <= 0 {
		return time.Hour, false
	}
	return time.Duration((1 - b.tokens) / l.limits.Rate * float64(time.Second)), false
}

// Keys is how many keys the limiter holds a bucket for.
func (l *Limiter) Keys() int {
	l.mu.Lock()
	defer l.mu.Unlock()
	return len(l.buckets)
}
