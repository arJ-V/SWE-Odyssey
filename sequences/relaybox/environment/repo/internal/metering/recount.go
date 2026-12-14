package metering

import (
	"context"
	"errors"
	"fmt"
	"time"

	"relaybox.invalid/relay/internal/store"
)

// Recount rebuilds an open day's counts from the sources, for when a day's numbers are in doubt (a
// restore moved the cursors back, or a bug in counting was fixed). It only touches open days: a
// closed day is final (ADR 0012), and a correction to one is finance's credit note.
//
// It runs in one transaction with the meter's cursors locked, so the meter cannot count the same
// rows meanwhile: the day's rows are deleted and counted again from every source row of that day the
// cursors have passed.

// ErrClosed is returned for a day that is closed.
var ErrClosed = errors.New("the day is closed; closed days are final")

// Recount recounts one open day and returns the new tenant-days.
func Recount(ctx context.Context, tx *store.Tx, day time.Time) ([]UsageDay, error) {
	day = Day(day)
	var closed bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM usage_days WHERE day = $1 AND closed_at IS NOT NULL)`, day).
		Scan(&closed); err != nil {
		return nil, err
	}
	if closed {
		return nil, fmt.Errorf("%s: %w", day.Format("2006-01-02"), ErrClosed)
	}
	logCursor, err := cursor(ctx, tx, "dispatch_log")
	if err != nil {
		return nil, err
	}
	replayCursor, err := cursor(ctx, tx, "replay_attempts")
	if err != nil {
		return nil, err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM usage_days WHERE day = $1`, day); err != nil {
		return nil, err
	}
	next := day.AddDate(0, 0, 1)
	rows, err := tx.Query(ctx, `SELECT l.tenant_id, l.kind, COALESCE(octet_length(e.payload::text), 0)
		FROM dispatch_log l
		LEFT JOIN deliveries d ON d.id = l.delivery_id
		LEFT JOIN events e ON e.id = d.event_id
		WHERE l.seq <= $1 AND l.dispatched_at >= $2 AND l.dispatched_at < $3
		UNION ALL
		SELECT d.tenant_id, 'replay', COALESCE(octet_length(e.payload::text), 0)
		FROM delivery_attempts a
		JOIN deliveries d ON d.id = a.delivery_id
		LEFT JOIN events e ON e.id = d.event_id
		WHERE a.kind = 'replay' AND a.id <= $4 AND a.started_at >= $2 AND a.started_at < $3`,
		logCursor, day, next, replayCursor)
	if err != nil {
		return nil, err
	}
	byTenant := map[string]*Counted{}
	for rows.Next() {
		var tenant, kind string
		var bytes int64
		if err := rows.Scan(&tenant, &kind, &bytes); err != nil {
			rows.Close()
			return nil, err
		}
		c := byTenant[tenant]
		if c == nil {
			c = &Counted{Tenant: tenant, Day: day}
			byTenant[tenant] = c
		}
		c.add(kind, bytes)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}
	m := &Meter{}
	for _, c := range byTenant {
		if err := m.addDay(ctx, tx, *c); err != nil {
			return nil, err
		}
	}
	return List(ctx, tx, "", day, day)
}
