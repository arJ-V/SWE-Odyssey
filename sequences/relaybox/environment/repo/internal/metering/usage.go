package metering

import (
	"context"
	"errors"
	"fmt"
	"time"

	"relaybox.invalid/relay/internal/store"
)

// Usage as the Meter API and `relayctl usage` read it.

// UsageDay is one tenant-day.
type UsageDay struct {
	Counted
	ClosedAt *time.Time
}

// Closed reports whether the day no longer changes.
func (u UsageDay) Closed() bool { return u.ClosedAt != nil }

// ErrRange is returned for a day range that is reversed or longer than MaxRange.
var ErrRange = errors.New("the day range is from_day <= to_day, at most 92 days")

// MaxRange is the most days one read may cover.
const MaxRange = 92

// ParseDay reads YYYY-MM-DD.
func ParseDay(s string) (time.Time, error) {
	d, err := time.Parse("2006-01-02", s)
	if err != nil {
		return time.Time{}, fmt.Errorf("day %q: YYYY-MM-DD", s)
	}
	return d, nil
}

// Range reads a day range; empty bounds default to the last 30 days before today.
func Range(from, to string, today time.Time) (time.Time, time.Time, error) {
	end, start := Day(today), Day(today).AddDate(0, 0, -29)
	var err error
	if to != "" {
		if end, err = ParseDay(to); err != nil {
			return time.Time{}, time.Time{}, err
		}
	}
	if from != "" {
		if start, err = ParseDay(from); err != nil {
			return time.Time{}, time.Time{}, err
		}
	} else if to != "" {
		start = end.AddDate(0, 0, -29)
	}
	if end.Before(start) || end.Sub(start) > (MaxRange-1)*24*time.Hour {
		return time.Time{}, time.Time{}, ErrRange
	}
	return start, end, nil
}

// List reads tenant-days in [from, to], by day then tenant ("" tenant: every tenant).
func List(ctx context.Context, q store.Querier, tenant string, from, to time.Time) ([]UsageDay, error) {
	rows, err := q.Query(ctx, `SELECT tenant_id, day, first_attempts, retries, replays, releases, probes, other,
			payload_bytes, closed_at
		FROM usage_days WHERE ($1 = '' OR tenant_id = $1) AND day BETWEEN $2 AND $3 ORDER BY day, tenant_id`,
		tenant, from, to)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []UsageDay
	for rows.Next() {
		var u UsageDay
		if err := rows.Scan(&u.Tenant, &u.Day, &u.FirstAttempts, &u.Retries, &u.Replays, &u.Releases, &u.Probes,
			&u.Other, &u.PayloadBytes, &u.ClosedAt); err != nil {
			return nil, err
		}
		out = append(out, u)
	}
	return out, rows.Err()
}

// Totals sums tenant-days per tenant.
func Totals(days []UsageDay) map[string]Counted {
	out := map[string]Counted{}
	for _, d := range days {
		t := out[d.Tenant]
		t.Tenant = d.Tenant
		t.FirstAttempts += d.FirstAttempts
		t.Retries += d.Retries
		t.Replays += d.Replays
		t.Releases += d.Releases
		t.Probes += d.Probes
		t.Other += d.Other
		t.PayloadBytes += d.PayloadBytes
		out[d.Tenant] = t
	}
	return out
}

// Lag is how many rows of each source the meter has not counted yet.
func Lag(ctx context.Context, q store.Querier) (map[string]int64, error) {
	out := map[string]int64{}
	var log, replays int64
	if err := q.QueryRow(ctx, `SELECT count(*) FROM dispatch_log
		WHERE seq > COALESCE((SELECT last_seq FROM meter_cursors WHERE source = 'dispatch_log'), 0)`).Scan(&log); err != nil {
		return nil, err
	}
	if err := q.QueryRow(ctx, `SELECT count(*) FROM delivery_attempts WHERE kind = 'replay'
		AND id > COALESCE((SELECT last_seq FROM meter_cursors WHERE source = 'replay_attempts'), 0)`).Scan(&replays); err != nil {
		return nil, err
	}
	out["dispatch_log"], out["replay_attempts"] = log, replays
	return out, nil
}
