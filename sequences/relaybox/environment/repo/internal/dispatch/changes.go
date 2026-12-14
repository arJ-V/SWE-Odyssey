package dispatch

import (
	"context"
	"log"

	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/natsx"
)

// relayChanges is the change relay (ADR 0001): it copies every outbox row into the audit trail
// (audit_log, the only writer of it; Admin.ListAuditEntries reads it) and broadcasts
// subscription and endpoint changes on relay.changes.<kind>, so workers can pre-warm their
// caches before a job needs the new version.
func (d *Dispatcher) relayChanges(ctx context.Context) error {
	rows, err := d.pool.Query(ctx, `SELECT seq, kind, aggregate, payload FROM outbox_events
		WHERE relayed_at IS NULL ORDER BY seq LIMIT 500`)
	if err != nil {
		return err
	}
	type change struct {
		seq             int64
		kind, aggregate string
		payload         []byte
	}
	var changes []change
	var seqs []int64
	for rows.Next() {
		var c change
		if err := rows.Scan(&c.seq, &c.kind, &c.aggregate, &c.payload); err != nil {
			rows.Close()
			return err
		}
		changes, seqs = append(changes, c), append(seqs, c.seq)
	}
	rows.Close()
	if len(seqs) == 0 {
		return nil
	}
	tx, err := d.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx) //nolint:errcheck
	if _, err := tx.Exec(ctx, `INSERT INTO audit_log (outbox_seq, tenant_id, kind, aggregate, aggregate_id, payload,
			recorded_at)
		SELECT seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at FROM outbox_events
		WHERE seq = ANY($1) ORDER BY seq`, seqs); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `UPDATE outbox_events SET relayed_at = $2 WHERE seq = ANY($1)`, seqs, clock.Now()); err != nil {
		return err
	}
	if err := tx.Commit(ctx); err != nil {
		return err
	}
	for _, c := range changes {
		if c.aggregate != "subscription" && c.aggregate != "endpoint" {
			continue
		}
		if err := d.nc.Publish(natsx.ChangeSubject(c.kind), c.payload); err != nil {
			log.Printf("%s: broadcast %s: %v", d.cfg.Instance, c.kind, err)
		}
	}
	return nil
}
