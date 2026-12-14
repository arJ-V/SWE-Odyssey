// Package singleton runs work in one process at a time (ADR 0010).
//
// A singleton is a row of relay.singletons (name, holder, lease_until). The process that holds
// the lease runs the work; it renews the lease every second and the lease expires 3 s after the
// last renewal, so another process takes over within a few seconds of the holder stopping.
// Leases use real time (clock.Real), never the platform clock. The rows come from
// db/seed/singletons.sql: a singleton without its row is never held, so its work never runs.
package singleton

import (
	"context"
	"log"
	"sync/atomic"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/pkg/clock"
)

// Lease timings.
const (
	Renew  = time.Second
	Expiry = 3 * time.Second
)

// Lease is this process's view of one singleton.
type Lease struct {
	Name     string
	Instance string
	held     atomic.Bool
}

// Held reports whether this process held the lease at its last renewal.
func (l *Lease) Held() bool { return l.held.Load() }

// Keep renews (or takes) the lease every second until ctx ends, then releases it.
func (l *Lease) Keep(ctx context.Context, pool *pgxpool.Pool) {
	tick, stop := clock.Pace(Renew)
	defer stop()
	for {
		l.held.Store(l.try(ctx, pool))
		select {
		case <-ctx.Done():
			if l.held.Load() {
				release, cancel := context.WithTimeout(context.Background(), 2*time.Second)
				_, _ = pool.Exec(release, `UPDATE singletons SET holder = NULL, lease_until = NULL
					WHERE name = $1 AND holder = $2`, l.Name, l.Instance)
				cancel()
			}
			return
		case <-tick:
		}
	}
}

func (l *Lease) try(ctx context.Context, pool *pgxpool.Pool) bool {
	now := clock.Real()
	tag, err := pool.Exec(ctx, `UPDATE singletons SET holder = $2, lease_until = $3, renewed_at = $4
		WHERE name = $1 AND (holder = $2 OR holder IS NULL OR lease_until < $4)`,
		l.Name, l.Instance, now.Add(Expiry), now)
	if err != nil {
		if ctx.Err() == nil {
			log.Printf("singleton %s: %v", l.Name, err)
		}
		return false
	}
	return tag.RowsAffected() == 1
}

// Run calls fn every `every` while this process holds the lease.
func Run(ctx context.Context, pool *pgxpool.Pool, name, instance string, every time.Duration,
	fn func(context.Context) error) *Lease {
	l := &Lease{Name: name, Instance: instance}
	go l.Keep(ctx, pool)
	go func() {
		tick, stop := clock.Pace(every)
		defer stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-tick:
			}
			if !l.Held() {
				continue
			}
			if err := fn(ctx); err != nil && ctx.Err() == nil {
				log.Printf("%s: %v", name, err)
			}
		}
	}()
	return l
}
