// Package metering is relay-meter (ADR 0012): what each tenant is billed for. A tenant pays for
// what was sent, so the meter counts the dispatch log (ADR 0002: one row per delivery handed to a
// worker, and nothing that was decided not to be sent) and the replays sent outside the claim
// (delivery_attempts of kind "replay"). Counts go to usage_days, one row per tenant and platform day.
// A day closes once the platform clock is past it by the grace period; a closed day never changes,
// and relay-meter hands it to finance (export.go).
package metering

import (
	"context"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
)

// Counted is one tenant-day increment.
type Counted struct {
	Tenant        string
	Day           time.Time // midnight UTC
	FirstAttempts int64
	Retries       int64
	Replays       int64
	Releases      int64
	Probes        int64
	Other         int64
	PayloadBytes  int64
}

// Total is every billed dispatch.
func (c Counted) Total() int64 {
	return c.FirstAttempts + c.Retries + c.Replays + c.Releases + c.Probes + c.Other
}

// Day is the platform day (UTC) of t.
func Day(t time.Time) time.Time {
	t = t.UTC()
	return time.Date(t.Year(), t.Month(), t.Day(), 0, 0, 0, 0, time.UTC)
}

// add counts one dispatch of kind into c.
func (c *Counted) add(kind string, bytes int64) {
	switch kind {
	case "first":
		c.FirstAttempts++
	case "retry":
		c.Retries++
	case "replay":
		c.Replays++
	case "release":
		c.Releases++
	case "probe":
		c.Probes++
	default:
		c.Other++
	}
	c.PayloadBytes += bytes
}

// Meter counts usage.
type Meter struct {
	Pool  *pgxpool.Pool
	Batch int           // rows read per source per step (default 5000)
	Grace time.Duration // how long after its end a day closes (default 2h of platform time)
	Logf  func(format string, args ...any)
}

var (
	countedTotal = metrics.Default.Counter("relay_meter_dispatches_counted_total", "Dispatches and replays the meter has counted.")
	daysClosed   = metrics.Default.Counter("relay_meter_days_closed_total", "Tenant-days the meter has closed.")
	meterLagSeq  = metrics.Default.Gauge("relay_meter_lag_rows", "dispatch_log rows not counted yet.")
)

func (m *Meter) batch() int {
	if m.Batch <= 0 {
		return 5000
	}
	return m.Batch
}

func (m *Meter) grace() time.Duration {
	if m.Grace <= 0 {
		return 2 * time.Hour
	}
	return m.Grace
}

func (m *Meter) logf(format string, args ...any) {
	if m.Logf != nil {
		m.Logf(format, args...)
	}
}

// cursor reads how far a source is counted, locking it for this transaction.
func cursor(ctx context.Context, tx *store.Tx, source string) (int64, error) {
	var seq int64
	err := tx.QueryRow(ctx, `SELECT last_seq FROM meter_cursors WHERE source = $1 FOR UPDATE`, source).Scan(&seq)
	if err == pgx.ErrNoRows {
		_, err = tx.Exec(ctx, `INSERT INTO meter_cursors (source, last_seq, updated_at) VALUES ($1, 0, $2)`, source, clock.Now())
		return 0, err
	}
	return seq, err
}

// sourceSQL reads the next rows of a source after a seq: tenant, kind, when, payload size, seq.
var sourceSQL = map[string]string{
	"dispatch_log": `SELECT l.tenant_id, l.kind, l.dispatched_at, COALESCE(octet_length(e.payload::text), 0), l.seq
		FROM dispatch_log l
		LEFT JOIN deliveries d ON d.id = l.delivery_id
		LEFT JOIN events e ON e.id = d.event_id
		WHERE l.seq > $1 ORDER BY l.seq LIMIT $2`,
	"replay_attempts": `SELECT d.tenant_id, 'replay', a.started_at, COALESCE(octet_length(e.payload::text), 0), a.id
		FROM delivery_attempts a
		JOIN deliveries d ON d.id = a.delivery_id
		LEFT JOIN events e ON e.id = d.event_id
		WHERE a.kind = 'replay' AND a.id > $1 ORDER BY a.id LIMIT $2`,
}

// Sources are what the meter counts, in the order it counts them.
var Sources = []string{"dispatch_log", "replay_attempts"}

// Step counts the next batch of every source, each in its own transaction with its cursor. It
// returns how many rows it counted. A day that is already closed is never changed: a row for it
// (which only a clock moved back could produce) is counted under the first open day after it, and
// logged.
func (m *Meter) Step(ctx context.Context) (int, error) {
	total := 0
	for _, source := range Sources {
		n, err := m.stepSource(ctx, source)
		if err != nil {
			return total, fmt.Errorf("%s: %w", source, err)
		}
		total += n
	}
	countedTotal.Add(uint64(total))
	return total, nil
}

func (m *Meter) stepSource(ctx context.Context, source string) (int, error) {
	n := 0
	err := store.InTx(ctx, m.Pool, func(tx *store.Tx) error {
		after, err := cursor(ctx, tx, source)
		if err != nil {
			return err
		}
		rows, err := tx.Query(ctx, sourceSQL[source], after, m.batch())
		if err != nil {
			return err
		}
		days := map[string]*Counted{}
		last := after
		for rows.Next() {
			var tenant, kind string
			var at time.Time
			var bytes, seq int64
			if err := rows.Scan(&tenant, &kind, &at, &bytes, &seq); err != nil {
				rows.Close()
				return err
			}
			day := Day(at)
			key := tenant + "/" + day.Format("2006-01-02")
			c := days[key]
			if c == nil {
				c = &Counted{Tenant: tenant, Day: day}
				days[key] = c
			}
			c.add(kind, bytes)
			last = seq
			n++
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return err
		}
		if n == 0 {
			return nil
		}
		for _, c := range days {
			if err := m.addDay(ctx, tx, *c); err != nil {
				return err
			}
		}
		_, err = tx.Exec(ctx, `UPDATE meter_cursors SET last_seq = $2, updated_at = $3 WHERE source = $1`, source, last,
			clock.Now())
		return err
	})
	return n, err
}

// addDay adds c to its tenant-day, or to the first open day after it if that day is closed.
func (m *Meter) addDay(ctx context.Context, tx *store.Tx, c Counted) error {
	var closed bool
	err := tx.QueryRow(ctx, `SELECT closed_at IS NOT NULL FROM usage_days WHERE tenant_id = $1 AND day = $2`,
		c.Tenant, c.Day).Scan(&closed)
	if err != nil && err != pgx.ErrNoRows {
		return err
	}
	for closed {
		m.logf("meter: %d dispatch(es) of %s on closed day %s counted on the next open day", c.Total(), c.Tenant,
			c.Day.Format("2006-01-02"))
		c.Day = c.Day.AddDate(0, 0, 1)
		err = tx.QueryRow(ctx, `SELECT closed_at IS NOT NULL FROM usage_days WHERE tenant_id = $1 AND day = $2`,
			c.Tenant, c.Day).Scan(&closed)
		if err == pgx.ErrNoRows {
			closed = false
		} else if err != nil {
			return err
		}
	}
	_, err = tx.Exec(ctx, `INSERT INTO usage_days (tenant_id, day, first_attempts, retries, replays, releases, probes, other,
			payload_bytes)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
		ON CONFLICT (tenant_id, day) DO UPDATE SET
			first_attempts = usage_days.first_attempts + EXCLUDED.first_attempts,
			retries = usage_days.retries + EXCLUDED.retries,
			replays = usage_days.replays + EXCLUDED.replays,
			releases = usage_days.releases + EXCLUDED.releases,
			probes = usage_days.probes + EXCLUDED.probes,
			other = usage_days.other + EXCLUDED.other,
			payload_bytes = usage_days.payload_bytes + EXCLUDED.payload_bytes`,
		c.Tenant, c.Day, c.FirstAttempts, c.Retries, c.Replays, c.Releases, c.Probes, c.Other, c.PayloadBytes)
	return err
}

// Close closes every tenant-day that ended more than the grace period ago (platform time) and whose
// sources are counted past its end. It returns the days it closed.
func (m *Meter) Close(ctx context.Context) ([]time.Time, error) {
	now := clock.Now()
	cutoff := Day(now.Add(-m.grace())) // days before this one are closable
	var closed []time.Time
	err := store.InTx(ctx, m.Pool, func(tx *store.Tx) error {
		// The dispatch log must be counted up to the cutoff: its newest uncounted row, if any, must be
		// later than the cutoff.
		var after int64
		if err := tx.QueryRow(ctx, `SELECT COALESCE((SELECT last_seq FROM meter_cursors WHERE source = 'dispatch_log'), 0)`).
			Scan(&after); err != nil {
			return err
		}
		var pending *time.Time
		if err := tx.QueryRow(ctx, `SELECT min(dispatched_at) FROM dispatch_log WHERE seq > $1`, after).Scan(&pending); err != nil {
			return err
		}
		if pending != nil && Day(*pending).Before(cutoff) {
			return nil // still counting a day that would close
		}
		var lag int64
		if err := tx.QueryRow(ctx, `SELECT count(*) FROM dispatch_log WHERE seq > $1`, after).Scan(&lag); err == nil {
			meterLagSeq.Set(float64(lag))
		}
		rows, err := tx.Query(ctx, `UPDATE usage_days SET closed_at = $2 WHERE closed_at IS NULL AND day < $1::date
			RETURNING day`, cutoff.Format("2006-01-02"), now)
		if err != nil {
			return err
		}
		seen := map[time.Time]bool{}
		for rows.Next() {
			var d time.Time
			if err := rows.Scan(&d); err != nil {
				rows.Close()
				return err
			}
			daysClosed.Inc()
			if !seen[d] {
				seen[d] = true
				closed = append(closed, d)
			}
		}
		rows.Close()
		return rows.Err()
	})
	return closed, err
}
