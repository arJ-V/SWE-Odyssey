// Package retry is the retry schedule (ADR 0006). Tiers are data, rows of retry_tiers: the delay
// before attempt n+1 is base × factor^(n-1), at most the tier's cap, scaled by a jitter factor
// in [0.9, 1.1]; after the tier's last attempt the delivery is dead.
package retry

import (
	"context"
	"fmt"
	"math/rand"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
)

// Tier is one row of retry_tiers.
type Tier struct {
	Name        string
	Base        time.Duration
	Factor      int64
	Cap         time.Duration
	MaxAttempts int
}

// Querier reads retry_tiers.
type Querier interface {
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
}

// Tiers caches retry_tiers; they change only with a release.
type Tiers struct {
	mu    sync.Mutex
	tiers map[string]Tier
}

// Get returns a tier, reading the table the first time.
func (t *Tiers) Get(ctx context.Context, q Querier, name string) (Tier, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.tiers == nil {
		rows, err := q.Query(ctx, `SELECT name, base_seconds, factor, cap_seconds, max_attempts FROM retry_tiers`)
		if err != nil {
			return Tier{}, err
		}
		defer rows.Close()
		tiers := map[string]Tier{}
		for rows.Next() {
			var tier Tier
			var base, capSeconds int64
			if err := rows.Scan(&tier.Name, &base, &tier.Factor, &capSeconds, &tier.MaxAttempts); err != nil {
				return Tier{}, err
			}
			tier.Base, tier.Cap = time.Duration(base)*time.Second, time.Duration(capSeconds)*time.Second
			tiers[tier.Name] = tier
		}
		if err := rows.Err(); err != nil {
			return Tier{}, err
		}
		t.tiers = tiers
	}
	tier, ok := t.tiers[name]
	if !ok {
		return Tier{}, fmt.Errorf("no retry tier %q", name)
	}
	return tier, nil
}

// Delay is the delay before attempt n+1, after attempt n failed (n >= 1), scaled by jitter.
func Delay(t Tier, n int, jitter float64) time.Duration {
	d := t.Base
	for i := 1; i < n; i++ {
		d *= time.Duration(t.Factor)
	}
	if d > t.Cap {
		d = t.Cap
	}
	return time.Duration(float64(d) * jitter)
}

// Jitter is a random factor in [0.9, 1.1].
func Jitter() float64 {
	return 0.9 + 0.2*rand.Float64()
}

// Exhausted reports whether attempt n was the tier's last.
func Exhausted(t Tier, n int) bool {
	return n >= t.MaxAttempts
}
