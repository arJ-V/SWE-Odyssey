package dispatch

import (
	"context"

	"relaybox.invalid/relay/pkg/clock"
)

const fanOutBatch = 500

// fanOut turns event.ingested outbox rows into deliveries: one per live, unpaused subscription
// of the event's tenant whose endpoint is enabled, due now, stamped with the subscription and
// endpoint versions it read (ADR 0001, "Versioned configuration"). The outbox rows are claimed
// with FOR UPDATE SKIP LOCKED, so the loop is safe in every process.
func (d *Dispatcher) fanOut(ctx context.Context) error {
	for {
		n, err := d.fanOutOnce(ctx)
		if err != nil || n < fanOutBatch {
			return err
		}
	}
}

func (d *Dispatcher) fanOutOnce(ctx context.Context) (int, error) {
	tx, err := d.pool.Begin(ctx)
	if err != nil {
		return 0, err
	}
	defer tx.Rollback(ctx) //nolint:errcheck
	rows, err := tx.Query(ctx, `SELECT seq, aggregate_id FROM outbox_events
		WHERE kind = 'event.ingested' AND fanned_out_at IS NULL
		ORDER BY seq LIMIT $1 FOR UPDATE SKIP LOCKED`, fanOutBatch)
	if err != nil {
		return 0, err
	}
	var seqs []int64
	var events []string
	for rows.Next() {
		var seq int64
		var event string
		if err := rows.Scan(&seq, &event); err != nil {
			rows.Close()
			return 0, err
		}
		seqs, events = append(seqs, seq), append(events, event)
	}
	rows.Close()
	if len(seqs) == 0 {
		return 0, nil
	}
	now := clock.Now()
	if _, err := tx.Exec(ctx, `INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state,
			attempt, next_attempt_at, config_versions, created_at, updated_at)
		SELECT 'dlv_' || replace(gen_random_uuid()::text, '-', ''), e.tenant_id, e.id, s.id, s.endpoint_id,
		       'pending', 1, $2, jsonb_build_object('subscription', s.version, 'endpoint', ep.version), $2, $2
		FROM unnest($1::text[]) WITH ORDINALITY AS b(event_id, ord)
		JOIN events e ON e.id = b.event_id
		JOIN subscriptions s ON s.tenant_id = e.tenant_id AND s.deleted_at IS NULL AND NOT s.paused
		JOIN endpoints ep ON ep.id = s.endpoint_id AND NOT ep.disabled
		ORDER BY b.ord, s.id`, events, now); err != nil {
		return 0, err
	}
	if _, err := tx.Exec(ctx, `UPDATE outbox_events SET fanned_out_at = $2 WHERE seq = ANY($1)`, seqs, now); err != nil {
		return 0, err
	}
	return len(seqs), tx.Commit(ctx)
}
