package replayjobs

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/worker"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
)

// The runner: relay-jobs runs one job at a time while it holds the replay_jobs lease. Each delivery
// a job matches is replayed under the rule of ADR 0003, like Admin.ReplayDelivery: what the
// subscription would send now (the event's body, the endpoint's current URL and secret, through the
// Sender), recorded as a "replay" attempt of the delivery. A delivery the subscription would not
// send now is passed over with the reason, never sent. Every delivery a job handled is an item, so
// a job resumed by another process (after a takeover) never handles a delivery twice.

// Sender sends one request (delivery.Sender; tests replace it).
type Sender interface {
	Send(ctx context.Context, r delivery.Request) delivery.Result
}

// Runner runs replay jobs.
type Runner struct {
	Pool     *pgxpool.Pool
	Sender   Sender
	Instance string
	Rate     float64 // sends per second per job (default 20)
	Batch    int     // deliveries read per query (default 100)
	Logf     func(format string, args ...any)
}

var (
	sentTotal    = metrics.Default.Counter("relay_replay_jobs_sent_total", "Deliveries sent again by replay jobs.")
	skippedTotal = metrics.Default.Counter("relay_replay_jobs_skipped_total", "Deliveries replay jobs passed over.")
	jobsFinished = metrics.Default.Counter("relay_replay_jobs_finished_total", "Replay jobs that finished.")
)

func (r *Runner) logf(format string, args ...any) {
	if r.Logf != nil {
		r.Logf(format, args...)
	}
}

func (r *Runner) rate() float64 {
	if r.Rate <= 0 {
		return 20
	}
	return r.Rate
}

func (r *Runner) batch() int {
	if r.Batch <= 0 {
		return 100
	}
	return r.Batch
}

// next is the oldest open job, or ErrNotFound.
func (r *Runner) next(ctx context.Context) (Job, error) {
	return scanJob(r.Pool.QueryRow(ctx, `SELECT `+jobColumns+` FROM replay_jobs j
		WHERE j.status IN ('pending', 'running') ORDER BY j.created_at, j.id LIMIT 1`))
}

// matchSQL selects the deliveries of a job not handled yet, in delivery order.
const matchSQL = `SELECT d.id, d.seq, d.event_id, d.subscription_id, d.endpoint_id, COALESCE(d.attempt, 1)
	FROM deliveries d
	WHERE d.tenant_id = $1 AND ($2 = '' OR d.endpoint_id = $2) AND ($3 = '' OR d.subscription_id = $3)
	  AND d.state::text = ANY ($4) AND d.created_at >= $5 AND d.created_at < $6 AND d.seq > $7
	  AND NOT EXISTS (SELECT 1 FROM replay_job_items i WHERE i.job_id = $8 AND i.delivery_id = d.id)
	ORDER BY d.seq LIMIT $9`

// start marks a pending job running, with how many deliveries it matches.
func (r *Runner) start(ctx context.Context, j Job) error {
	return store.InTx(ctx, r.Pool, func(tx *store.Tx) error {
		var matched int64
		if err := tx.QueryRow(ctx, `SELECT count(*) FROM deliveries d
			WHERE d.tenant_id = $1 AND ($2 = '' OR d.endpoint_id = $2) AND ($3 = '' OR d.subscription_id = $3)
			  AND d.state::text = ANY ($4) AND d.created_at >= $5 AND d.created_at < $6`,
			j.TenantID, j.EndpointID, j.SubscriptionID, j.States, j.From, j.To).Scan(&matched); err != nil {
			return err
		}
		tag, err := tx.Exec(ctx, `UPDATE replay_jobs SET status = 'running', started_at = $2, matched = $3
			WHERE id = $1 AND status = 'pending'`, j.ID, clock.Now(), matched)
		if err != nil || tag.RowsAffected() == 0 {
			return err
		}
		r.logf("replay job %s: %d deliveries (%s)", j.ID, matched, j.Reason)
		return tx.Emit(ctx, "replay_job.updated", store.Change{Tenant: j.TenantID, Aggregate: "replay_job", ID: j.ID,
			Data: map[string]any{"status": Running, "matched": matched}})
	})
}

// finish ends a running job.
func (r *Runner) finish(ctx context.Context, j Job, status, msg string) error {
	return store.InTx(ctx, r.Pool, func(tx *store.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE replay_jobs SET status = $2, finished_at = $3, error = $4
			WHERE id = $1 AND status = 'running'`, j.ID, status, clock.Now(), msg)
		if err != nil || tag.RowsAffected() == 0 {
			return err
		}
		if status == Finished {
			jobsFinished.Inc()
		}
		var replayed, skipped int64
		if err := tx.QueryRow(ctx, `SELECT count(*) FILTER (WHERE outcome <> 'skipped'), count(*) FILTER (WHERE outcome = 'skipped')
			FROM replay_job_items WHERE job_id = $1`, j.ID).Scan(&replayed, &skipped); err != nil {
			return err
		}
		r.logf("replay job %s %s: %d replayed, %d passed over", j.ID, status, replayed, skipped)
		return tx.Emit(ctx, "replay_job.updated", store.Change{Tenant: j.TenantID, Aggregate: "replay_job", ID: j.ID,
			Data: map[string]any{"status": status, "replayed": replayed, "skipped": skipped, "error": msg}})
	})
}

// target is one delivery a job matched.
type target struct {
	id, eventID, subscriptionID, endpointID string
	seq                                     int64
	attempt                                 int
}

// Step does one batch of the oldest open job. It reports whether there was work.
func (r *Runner) Step(ctx context.Context) (bool, error) {
	j, err := r.next(ctx)
	if errors.Is(err, store.ErrNotFound) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	if j.Status == Pending {
		if err := r.start(ctx, j); err != nil {
			return false, err
		}
		return true, nil
	}
	var after int64
	if err := r.Pool.QueryRow(ctx, `SELECT COALESCE(max(seq), 0) FROM replay_job_items WHERE job_id = $1`, j.ID).
		Scan(&after); err != nil {
		return false, err
	}
	rows, err := r.Pool.Query(ctx, matchSQL, j.TenantID, j.EndpointID, j.SubscriptionID, j.States, j.From, j.To, after,
		j.ID, r.batch())
	if err != nil {
		return false, err
	}
	targets, err := pgx.CollectRows(rows, func(row pgx.CollectableRow) (target, error) {
		var t target
		err := row.Scan(&t.id, &t.seq, &t.eventID, &t.subscriptionID, &t.endpointID, &t.attempt)
		return t, err
	})
	if err != nil {
		return false, err
	}
	if len(targets) == 0 {
		return true, r.finish(ctx, j, Finished, "")
	}
	gap := time.Duration(float64(time.Second) / r.rate())
	for _, t := range targets {
		var status string
		if err := r.Pool.QueryRow(ctx, `SELECT status FROM replay_jobs WHERE id = $1`, j.ID).Scan(&status); err != nil {
			return false, err
		}
		if status != Running {
			return true, nil // cancelled meanwhile
		}
		if err := r.replay(ctx, j, t); err != nil {
			return false, fmt.Errorf("job %s, delivery %s: %w", j.ID, t.id, err)
		}
		if !clock.Sleep(ctx, gap) {
			return true, ctx.Err()
		}
	}
	return true, nil
}

// replay handles one delivery of a job.
func (r *Runner) replay(ctx context.Context, j Job, t target) error {
	skip := func(note string) error {
		skippedTotal.Inc()
		_, err := r.Pool.Exec(ctx, `INSERT INTO replay_job_items (job_id, delivery_id, seq, outcome, note, done_at)
			VALUES ($1, $2, $3, 'skipped', $4, $5) ON CONFLICT DO NOTHING`, j.ID, t.id, t.seq, note, clock.Now())
		return err
	}
	sub, err := worker.LoadSubscription(ctx, r.Pool, t.subscriptionID)
	if err != nil {
		return err
	}
	switch {
	case sub.Deleted:
		return skip("the subscription is deleted")
	case sub.Paused:
		return skip("the subscription is paused")
	}
	endpoint, err := worker.LoadEndpoint(ctx, r.Pool, t.endpointID)
	if err != nil {
		return err
	}
	if endpoint.Disabled {
		return skip("the endpoint is disabled")
	}
	b, err := breaker.Get(ctx, r.Pool, t.endpointID)
	if err != nil {
		return err
	}
	if b.State != "closed" {
		return skip("the endpoint's breaker is " + b.State)
	}
	event, err := store.GetEvent(ctx, r.Pool, t.eventID)
	if err != nil {
		return err
	}
	started := clock.Now()
	res := r.Sender.Send(ctx, delivery.Request{DeliveryID: t.id, EventID: event.ID, EventType: event.Type,
		Attempt: t.attempt, URL: endpoint.URL, Secret: endpoint.Secret, Body: event.Payload, Replay: true})
	out := delivery.Classify(res)
	if err := store.RecordAttempt(ctx, r.Pool, store.Attempt{DeliveryID: t.id, Attempt: t.attempt, Kind: "replay",
		StartedAt: started, Outcome: string(out.Class), Status: out.Status, Error: out.Err, Duration: res.Duration,
		Worker: r.Instance}); err != nil {
		return err
	}
	sentTotal.Inc()
	var status any
	if out.Status != 0 {
		status = out.Status
	}
	_, err = r.Pool.Exec(ctx, `INSERT INTO replay_job_items (job_id, delivery_id, seq, outcome, status_code, done_at)
		VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT DO NOTHING`, j.ID, t.id, t.seq, string(out.Class), status, clock.Now())
	return err
}

// Held is what the runner asks of its lease.
type Held interface{ Held() bool }

// Run runs jobs while lease is held, until ctx ends. Between jobs (and while another process holds
// the lease) it looks for work every idle.
func (r *Runner) Run(ctx context.Context, lease Held, idle time.Duration) error {
	for {
		worked := false
		if lease.Held() {
			var err error
			worked, err = r.Step(ctx)
			if err != nil && ctx.Err() == nil {
				r.logf("replay jobs: %v", err)
			}
		}
		if ctx.Err() != nil {
			return nil
		}
		if !worked && !clock.Sleep(ctx, idle) {
			return nil
		}
	}
}
