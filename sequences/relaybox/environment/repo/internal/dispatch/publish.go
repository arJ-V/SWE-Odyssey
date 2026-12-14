package dispatch

import (
	"context"
	"encoding/json"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/nats-io/nats.go/jetstream"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/natsx"
)

// Job is what a worker gets for one delivery (stream DELIVER, subject relay.deliver.<tenant>).
type Job struct {
	DeliveryID string         `json:"delivery_id"`
	TenantID   string         `json:"tenant_id"`
	Attempt    int            `json:"attempt"`
	Kind       string         `json:"kind"` // first, retry, probe, release
	Versions   store.Versions `json:"versions"`
	Dispatcher string         `json:"dispatcher"`
}

// Publisher hands deliveries to the workers.
type Publisher struct {
	pool     *pgxpool.Pool
	js       jetstream.JetStream
	instance string
	lease    time.Duration
}

// Dispatch is the send loop's path: in one transaction it claims deliveries with claim, marks
// them in flight under this process's lease and logs them; after the commit it publishes their
// jobs. A delivery is first or retry by its attempt number.
func (p *Publisher) Dispatch(ctx context.Context, claim func(pgx.Tx) ([]Claimed, error)) (int, error) {
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return 0, err
	}
	defer tx.Rollback(ctx) //nolint:errcheck
	claimed, err := claim(tx)
	if err != nil || len(claimed) == 0 {
		return 0, err
	}
	ids := make([]string, len(claimed))
	jobs := make([]Job, len(claimed))
	for i, c := range claimed {
		kind := "first"
		if c.Attempt > 1 {
			kind = "retry"
		}
		ids[i] = c.ID
		jobs[i] = Job{DeliveryID: c.ID, TenantID: c.TenantID, Attempt: c.Attempt, Kind: kind, Versions: c.Versions,
			Dispatcher: p.instance}
	}
	if _, err := tx.Exec(ctx, `UPDATE deliveries SET state = 'in_flight', lease_owner = $2, lease_until = $3,
			updated_at = $4
		WHERE id = ANY($1)`, ids, p.instance, clock.Real().Add(p.lease), clock.Now()); err != nil {
		return 0, err
	}
	return len(jobs), p.logAndPublish(ctx, tx, jobs)
}

// PublishDirect hands the named deliveries to the workers; kind says why (probe, release, retry: a
// retry's next attempt is counted here).
func (p *Publisher) PublishDirect(ctx context.Context, ids []string, kind string) error {
	if len(ids) == 0 {
		return nil
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx) //nolint:errcheck
	rows, err := tx.Query(ctx, `UPDATE deliveries SET state = 'in_flight', lease_owner = $2, lease_until = $3,
			updated_at = $4,
			attempt = CASE WHEN $5 = 'retry' THEN COALESCE(attempt, 0) + 1 ELSE COALESCE(attempt, 1) END
		WHERE id = ANY($1)
		RETURNING id, tenant_id, attempt, config_versions`, ids, p.instance, clock.Real().Add(p.lease), clock.Now(), kind)
	if err != nil {
		return err
	}
	var jobs []Job
	for rows.Next() {
		j := Job{Kind: kind, Dispatcher: p.instance}
		if err := rows.Scan(&j.DeliveryID, &j.TenantID, &j.Attempt, &j.Versions); err != nil {
			rows.Close()
			return err
		}
		jobs = append(jobs, j)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return err
	}
	return p.logAndPublish(ctx, tx, jobs)
}

// logAndPublish appends one dispatch_log row per job (ADR 0002: the log is what was handed to a
// worker), commits tx and publishes the jobs.
func (p *Publisher) logAndPublish(ctx context.Context, tx pgx.Tx, jobs []Job) error {
	if len(jobs) == 0 {
		return tx.Commit(ctx)
	}
	tenants, deliveries, kinds := make([]string, len(jobs)), make([]string, len(jobs)), make([]string, len(jobs))
	for i, j := range jobs {
		tenants[i], deliveries[i], kinds[i] = j.TenantID, j.DeliveryID, j.Kind
	}
	if _, err := tx.Exec(ctx, `INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at)
		SELECT t, d, k, $4, $5 FROM unnest($1::text[], $2::text[], $3::text[]) WITH ORDINALITY AS j(t, d, k, ord)
		ORDER BY ord`, tenants, deliveries, kinds, p.instance, clock.Now()); err != nil {
		return err
	}
	if err := tx.Commit(ctx); err != nil {
		return err
	}
	for _, j := range jobs {
		data, err := json.Marshal(j)
		if err != nil {
			return err
		}
		if _, err := p.js.Publish(ctx, natsx.DeliverSubject(j.TenantID), data); err != nil {
			// The delivery stays in flight until its lease expires; the sweep then makes it
			// pending again.
			return fmt.Errorf("publish job for %s: %w", j.DeliveryID, err)
		}
	}
	return nil
}
