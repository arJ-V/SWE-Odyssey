package main

import (
	"context"
	"flag"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/metering"
	"relaybox.invalid/relay/internal/metrics"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// relayctl top: what the system is doing now, from the database (ADR 0018): who the latest
// dispatches went to, what is in flight and where, the breakers, the singleton leases and who holds
// them, and the background work (change relay, meter, replay jobs, audit export).

func init() {
	register("top", command{cmdTop, "top [--window N] [--watch SECONDS]"})
}

func cmdTop(ctx context.Context, args []string) error {
	fs := flag.NewFlagSet("top", flag.ContinueOnError)
	window := fs.Int("window", 2000, "dispatch_log rows the shares are computed over")
	watch := fs.Int("watch", 0, "refresh every N seconds (0: once)")
	if err := fs.Parse(args); err != nil || fs.NArg() > 0 || *window <= 0 || *watch < 0 {
		return errUsage
	}
	_, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	defer pool.Close()
	for {
		if *watch > 0 {
			fmt.Print("\033[H\033[2J")
		}
		if err := printTop(ctx, pool, *window); err != nil {
			return err
		}
		if *watch == 0 || !clock.Sleep(ctx, time.Duration(*watch)*time.Second) {
			return nil
		}
	}
}

func printTop(ctx context.Context, pool *pgxpool.Pool, window int) error {
	now, err := clock.Read(ctx, pool)
	if err != nil {
		return err
	}
	real := clock.Real()
	paused, reason, err := store.DispatchPaused(ctx, pool)
	if err != nil {
		return err
	}
	mode, err := store.ClaimMode(ctx, pool)
	if err != nil {
		return err
	}
	state := "running"
	if paused {
		state = "PAUSED (" + reason + ")"
	}
	fmt.Printf("platform clock %s   dispatching %s, claim mode %s\n\n", now.UTC().Format(time.RFC3339), state, mode)

	shares, err := metrics.TenantShares(ctx, pool, window)
	if err != nil {
		return err
	}
	fmt.Printf("latest %d dispatches by tenant\n", window)
	if len(shares) == 0 {
		fmt.Println("  none")
	}
	for i, s := range shares {
		if i == 15 {
			fmt.Printf("  ... %d more tenant(s)\n", len(shares)-15)
			break
		}
		kinds := make([]string, 0, len(s.ByKind))
		for k, n := range s.ByKind {
			kinds = append(kinds, fmt.Sprintf("%s %d", k, n))
		}
		sort.Strings(kinds)
		fmt.Printf("  %-22s %6d  %5.1f%%  %s\n", s.Tenant, s.Dispatches, 100*s.Share, strings.Join(kinds, ", "))
	}

	fmt.Println("\ndeliveries")
	rows, err := pool.Query(ctx, `SELECT state::text, count(*) FROM deliveries GROUP BY state ORDER BY state`)
	if err != nil {
		return err
	}
	var parts []string
	for rows.Next() {
		var s string
		var n int64
		if err := rows.Scan(&s, &n); err != nil {
			rows.Close()
			return err
		}
		parts = append(parts, fmt.Sprintf("%s %d", s, n))
	}
	rows.Close()
	fmt.Printf("  %s\n", strings.Join(parts, "  "))
	rows, err = pool.Query(ctx, `SELECT lease_owner, count(*), min(lease_until) FROM deliveries
		WHERE state = 'in_flight' GROUP BY lease_owner ORDER BY lease_owner`)
	if err != nil {
		return err
	}
	for rows.Next() {
		var owner *string
		var n int64
		var until *time.Time
		if err := rows.Scan(&owner, &n, &until); err != nil {
			rows.Close()
			return err
		}
		who := "(no owner)"
		if owner != nil {
			who = *owner
		}
		lease := ""
		if until != nil && until.Before(real) {
			lease = "  oldest lease expired"
		}
		fmt.Printf("  in flight at %-16s %5d%s\n", who, n, lease)
	}
	rows.Close()

	fmt.Println("\nbreakers")
	rows, err = pool.Query(ctx, `SELECT state, count(*) FROM endpoint_breakers GROUP BY state ORDER BY state`)
	if err != nil {
		return err
	}
	parts = parts[:0]
	for rows.Next() {
		var s string
		var n int64
		if err := rows.Scan(&s, &n); err != nil {
			rows.Close()
			return err
		}
		parts = append(parts, fmt.Sprintf("%s %d", s, n))
	}
	rows.Close()
	fmt.Printf("  %s\n", strings.Join(parts, "  "))

	fmt.Println("\nsingleton leases")
	// Times as Postgres writes them, and the lease's state against real time, worked out in SQL:
	// whatever a row holds is shown as it is.
	rows, err = pool.Query(ctx, `SELECT name, holder, to_char(lease_until AT TIME ZONE 'UTC', 'HH24:MI:SS'),
			lease_until::text, extract(epoch FROM $1 - lease_until)::float8, renewed_at
		FROM singletons ORDER BY name`, real)
	if err != nil {
		return err
	}
	for rows.Next() {
		var name string
		var holder, clockText, raw *string
		var past *float64
		var renewed *time.Time
		if err := rows.Scan(&name, &holder, &clockText, &raw, &past, &renewed); err != nil {
			rows.Close()
			return err
		}
		fmt.Printf("  %-16s %s\n", name, leaseText(holder, clockText, raw, past, renewed, real))
	}
	rows.Close()

	fmt.Println("\nbackground work")
	var unrelayed int64
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM outbox_events WHERE relayed_at IS NULL`).Scan(&unrelayed); err != nil {
		return err
	}
	fmt.Printf("  change relay   %d outbox row(s) not yet in the audit trail\n", unrelayed)
	lag, err := metering.Lag(ctx, pool)
	if err != nil {
		return err
	}
	fmt.Printf("  meter          %d dispatch_log row(s), %d replay(s) not counted\n", lag["dispatch_log"], lag["replay_attempts"])
	var jobs, failing int64
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM replay_jobs WHERE status IN ('pending', 'running')`).Scan(&jobs); err != nil {
		return err
	}
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM audit_sink_state s JOIN audit_sinks k ON k.id = s.sink_id
		WHERE k.deleted_at IS NULL AND s.failures > 0`).Scan(&failing); err != nil {
		return err
	}
	fmt.Printf("  replay jobs    %d open\n  audit export   %d sink(s) failing\n", jobs, failing)
	return nil
}

// leaseText describes a singleton lease: free, held, or held by a holder whose lease ran out (a
// process that stopped without releasing it; anyone may take it over). clockText is the lease's end
// as a UTC clock time, raw as Postgres writes it, past how many seconds ago it ended (negative: ahead).
func leaseText(holder, clockText, raw *string, past *float64, renewed *time.Time, real time.Time) string {
	if holder == nil || *holder == "" {
		return "free"
	}
	switch {
	case raw == nil:
		return "held by " + *holder + " (no lease time)"
	case past != nil && *past > 0:
		return fmt.Sprintf("held by %s, lease ran out %s ago", *holder, (time.Duration(*past * float64(time.Second))).Round(time.Second))
	case clockText == nil:
		return "held by " + *holder + ", lease until " + *raw
	}
	text := fmt.Sprintf("held by %s, lease until %s", *holder, *clockText)
	if renewed != nil {
		text += fmt.Sprintf(" (renewed %s ago)", real.Sub(*renewed).Round(time.Second))
	}
	return text
}
