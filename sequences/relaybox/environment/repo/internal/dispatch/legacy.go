package dispatch

import (
	"context"
	"errors"
	"log"

	"github.com/nats-io/nats.go/jetstream"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/natsx"
)

// consumeLegacy fans out the events that came in through the v0 HTTP bridge (internal/bridge):
// their ids arrive on stream LEGACY (consumer legacy-fanout). The bridge writes them without an
// outbox row, so the fan-out never sees them; this loop makes their deliveries directly.
//
// The live setting legacy_consumer of dispatch_settings ("running" without a row) can hold the
// consumer: while it is "paused", the loop takes nothing from the stream.
func (d *Dispatcher) consumeLegacy(ctx context.Context) error {
	state, err := store.Setting(ctx, d.pool, "legacy_consumer", "running")
	if err != nil || state == "paused" {
		return err
	}
	if d.legacy == nil {
		cons, err := d.js.Consumer(ctx, natsx.LegacyStream, natsx.LegacyConsumer)
		if errors.Is(err, jetstream.ErrStreamNotFound) || errors.Is(err, jetstream.ErrConsumerNotFound) {
			return nil
		}
		if err != nil {
			return err
		}
		d.legacy = cons
	}
	batch, err := d.legacy.FetchNoWait(100)
	if err != nil {
		return err
	}
	for msg := range batch.Messages() {
		if err := d.fanOutLegacy(ctx, string(msg.Data())); err != nil {
			log.Printf("%s: legacy event %s: %v", d.cfg.Instance, msg.Data(), err)
			_ = msg.Nak()
			continue
		}
		_ = msg.Ack()
	}
	return batch.Error()
}

// fanOutLegacy makes the deliveries of one bridge event and marks the event fanned out.
func (d *Dispatcher) fanOutLegacy(ctx context.Context, eventID string) error {
	tx, err := d.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx) //nolint:errcheck
	now := clock.Now()
	tag, err := tx.Exec(ctx, `UPDATE events SET legacy_fanned_out_at = $2
		WHERE id = $1 AND legacy_fanned_out_at IS NULL`, eventID, now)
	if err != nil || tag.RowsAffected() == 0 {
		return err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state,
			attempt, next_attempt_at, config_versions, created_at, updated_at)
		SELECT 'dlv_' || replace(gen_random_uuid()::text, '-', ''), e.tenant_id, e.id, s.id, s.endpoint_id,
		       'pending', 1, $2, jsonb_build_object('subscription', s.version, 'endpoint', ep.version), $2, $2
		FROM events e
		JOIN subscriptions s ON s.tenant_id = e.tenant_id AND s.deleted_at IS NULL AND NOT s.paused
		JOIN endpoints ep ON ep.id = s.endpoint_id AND NOT ep.disabled
		WHERE e.id = $1 ORDER BY s.id`, eventID, now); err != nil {
		return err
	}
	return tx.Commit(ctx)
}
