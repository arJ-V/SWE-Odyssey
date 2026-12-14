// Package clock is the only place relaybox reads the time (ADR 0007).
//
// Business time (schedules, retry delays, Retry-After dates, cooldowns, windows, the signature's
// t) is the platform clock, platform.sim_clock in Postgres: it moves only when someone calls
// platform.clock_advance, which announces the move with NOTIFY relay_clock. Now() returns it. A
// notification is only a cue to read the clock again: anyone may send one, so its payload is
// never taken for the time.
//
// Liveness time (leases, singleton leases, heartbeats, HTTP timeouts, poll pacing) is the host's
// real clock: Real(), Since(), Pace() and Sleep(). A jump of the platform clock must never expire
// a lease, so the two are never mixed. SQL never calls now(): the time is passed in.
package clock

import (
	"context"
	"errors"
	"fmt"
	"log"
	"sync/atomic"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// Querier is what Read and Advance need (a pool, a connection or a transaction).
type Querier interface {
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
}

var platformNanos atomic.Int64

// Start reads the platform clock and keeps Now() current: it re-reads the clock whenever
// relay_clock is notified (on a dedicated connection) and every second as a fallback. It returns
// once the first value is known.
func Start(ctx context.Context, pool *pgxpool.Pool) error {
	t, err := Read(ctx, pool)
	if err != nil {
		return err
	}
	set(t)
	go follow(ctx, pool)
	return nil
}

// Now is the platform clock (business time). It panics if Start was never called, so a process
// cannot silently run on the host's clock.
func Now() time.Time {
	n := platformNanos.Load()
	if n == 0 {
		panic("clock.Now before clock.Start")
	}
	return time.Unix(0, n).UTC()
}

// Started reports whether Now() may be called.
func Started() bool { return platformNanos.Load() != 0 }

// Read returns the platform clock as stored.
func Read(ctx context.Context, q Querier) (time.Time, error) {
	var t time.Time
	if err := q.QueryRow(ctx, `SELECT now FROM platform.sim_clock`).Scan(&t); err != nil {
		return time.Time{}, fmt.Errorf("read the platform clock: %w", err)
	}
	return t.UTC(), nil
}

// Advance moves the platform clock forward by d and returns the new time.
func Advance(ctx context.Context, q Querier, d time.Duration) (time.Time, error) {
	if d < 0 {
		return time.Time{}, errors.New("the platform clock only moves forward")
	}
	var t time.Time
	err := q.QueryRow(ctx, `SELECT platform.clock_advance(make_interval(secs => $1))`, d.Seconds()).Scan(&t)
	if err != nil {
		return time.Time{}, fmt.Errorf("advance the platform clock: %w", err)
	}
	return t.UTC(), nil
}

// Use sets Now() for tools and tests that do not follow the clock.
func Use(t time.Time) { set(t) }

func set(t time.Time) {
	for {
		old := platformNanos.Load()
		n := t.UnixNano()
		if n <= old || platformNanos.CompareAndSwap(old, n) {
			return
		}
	}
}

func follow(ctx context.Context, pool *pgxpool.Pool) {
	go func() {
		for ctx.Err() == nil {
			if t, err := Read(ctx, pool); err == nil {
				set(t)
			}
			Sleep(ctx, time.Second)
		}
	}()
	for ctx.Err() == nil {
		if err := listen(ctx, pool); err != nil && ctx.Err() == nil {
			log.Printf("clock: listening for relay_clock: %v", err)
			Sleep(ctx, time.Second)
		}
	}
}

// listen follows relay_clock on a connection of its own, outside the pool, so closing the pool
// never waits for it.
func listen(ctx context.Context, pool *pgxpool.Pool) error {
	conn, err := pgx.ConnectConfig(ctx, pool.Config().ConnConfig.Copy())
	if err != nil {
		return err
	}
	defer conn.Close(context.Background())
	if _, err := conn.Exec(ctx, "LISTEN relay_clock"); err != nil {
		return err
	}
	for {
		if _, err := conn.WaitForNotification(ctx); err != nil {
			return err
		}
		if t, err := Read(ctx, pool); err == nil {
			set(t)
		}
	}
}

// Real is the host's clock, for liveness only.
func Real() time.Time { return time.Now() }

// Since is the real time elapsed since t (a value of Real()).
func Since(t time.Time) time.Duration { return time.Since(t) }

// Pace returns a ticker channel for a poll loop and a function that stops it.
func Pace(d time.Duration) (<-chan time.Time, func()) {
	t := time.NewTicker(d)
	return t.C, t.Stop
}

// Sleep waits d of real time; false if ctx ended first.
func Sleep(ctx context.Context, d time.Duration) bool {
	if d <= 0 {
		return ctx.Err() == nil
	}
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return false
	case <-t.C:
		return true
	}
}
