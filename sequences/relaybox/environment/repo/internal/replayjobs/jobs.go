// Package replayjobs is bulk replay (ADR 0016): every delivery of an endpoint or a subscription in a
// window, in the states asked for, sent again under the replay rule of ADR 0003. A dead-letter
// redrive is a job over "dead" deliveries; a support re-send of a bad hour is a job over "succeeded"
// ones. Jobs are created through Admin.CreateReplayJob (or `relayctl replay create`) and run by
// relay-jobs, one job at a time, paced.
package replayjobs

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// MaxWindow is the longest window one job may cover.
const MaxWindow = 31 * 24 * time.Hour

// Statuses of a job.
const (
	Pending   = "pending"
	Running   = "running"
	Finished  = "finished"
	Cancelled = "cancelled"
	Failed    = "failed"
)

// Replayable are the delivery states a job may replay: what reached its end. A delivery still in
// flight, pending, scheduled or held is on its way; replaying it would send it twice.
var Replayable = []string{"dead", "succeeded"}

// Job is one replay job.
type Job struct {
	ID             string
	TenantID       string
	EndpointID     string
	SubscriptionID string
	From, To       time.Time
	States         []string
	Status         string
	Matched        int64
	Reason         string
	CreatedBy      string
	CreatedAt      time.Time
	StartedAt      *time.Time
	FinishedAt     *time.Time
	Error          string
	// From replay_job_items:
	Replayed int64 // sent, whatever the receiver answered
	Skipped  int64 // passed over (see Item.Note)
}

// Open reports whether the job may still send.
func (j Job) Open() bool { return j.Status == Pending || j.Status == Running }

// ErrNotOpen is returned when a finished, cancelled or failed job is cancelled.
var ErrNotOpen = errors.New("the job is no longer open")

// Spec is what Create needs.
type Spec struct {
	TenantID       string
	EndpointID     string
	SubscriptionID string
	From, To       time.Time
	States         []string
	Reason         string
	CreatedBy      string // the key that asked
}

// normalizeStates checks and sorts the states a job replays; none means "dead" (a redrive).
func normalizeStates(states []string) ([]string, error) {
	if len(states) == 0 {
		return []string{"dead"}, nil
	}
	seen := map[string]bool{}
	var out []string
	for _, s := range states {
		s = strings.ToLower(strings.TrimSpace(s))
		ok := false
		for _, r := range Replayable {
			ok = ok || r == s
		}
		if !ok {
			return nil, fmt.Errorf("state %q: a job replays %s deliveries only", s, strings.Join(Replayable, " or "))
		}
		if !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	sort.Strings(out)
	return out, nil
}

// Validate checks a spec against the platform clock's now.
func Validate(s Spec, now time.Time) (Spec, error) {
	if s.EndpointID == "" && s.SubscriptionID == "" {
		return s, errors.New("a job names an endpoint or a subscription")
	}
	if s.From.IsZero() || s.To.IsZero() || !s.From.Before(s.To) {
		return s, errors.New("the window is from_time < to_time")
	}
	if s.To.Sub(s.From) > MaxWindow {
		return s, fmt.Errorf("the window is at most %d days; split the job", int(MaxWindow.Hours()/24))
	}
	if s.From.After(now) {
		return s, errors.New("the window starts in the future")
	}
	if strings.TrimSpace(s.Reason) == "" {
		return s, errors.New("a job says why (the support case or incident)")
	}
	states, err := normalizeStates(s.States)
	if err != nil {
		return s, err
	}
	s.States = states
	return s, nil
}

// Create stores a pending job. The endpoint and subscription must be the tenant's, and the
// subscription must be the endpoint's when both are given.
func Create(ctx context.Context, tx *store.Tx, s Spec) (Job, error) {
	s, err := Validate(s, clock.Now())
	if err != nil {
		return Job{}, err
	}
	if s.EndpointID != "" {
		ep, err := store.GetEndpoint(ctx, tx, s.EndpointID)
		if err != nil {
			return Job{}, err
		}
		if ep.TenantID != s.TenantID {
			return Job{}, fmt.Errorf("endpoint %s is not tenant %s's", s.EndpointID, s.TenantID)
		}
	}
	if s.SubscriptionID != "" {
		sub, err := store.GetSubscription(ctx, tx, s.SubscriptionID)
		if err != nil {
			return Job{}, err
		}
		if sub.TenantID != s.TenantID {
			return Job{}, fmt.Errorf("subscription %s is not tenant %s's", s.SubscriptionID, s.TenantID)
		}
		if s.EndpointID != "" && sub.EndpointID != s.EndpointID {
			return Job{}, fmt.Errorf("subscription %s delivers to %s, not %s", s.SubscriptionID, sub.EndpointID, s.EndpointID)
		}
	}
	j := Job{ID: "rpj_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:20], TenantID: s.TenantID,
		EndpointID: s.EndpointID, SubscriptionID: s.SubscriptionID, From: s.From.UTC(), To: s.To.UTC(),
		States: s.States, Status: Pending, Reason: s.Reason, CreatedBy: s.CreatedBy, CreatedAt: clock.Now()}
	if _, err := tx.Exec(ctx, `INSERT INTO replay_jobs (id, tenant_id, endpoint_id, subscription_id, from_time, to_time,
			states, status, reason, created_by, created_at)
		VALUES ($1, $2, NULLIF($3, ''), NULLIF($4, ''), $5, $6, $7, $8, $9, $10, $11)`,
		j.ID, j.TenantID, j.EndpointID, j.SubscriptionID, j.From, j.To, j.States, j.Status, j.Reason, j.CreatedBy,
		j.CreatedAt); err != nil {
		return Job{}, err
	}
	err = tx.Emit(ctx, "replay_job.created", store.Change{Tenant: j.TenantID, Aggregate: "replay_job", ID: j.ID,
		Data: map[string]any{"endpoint_id": j.EndpointID, "subscription_id": j.SubscriptionID,
			"from": j.From, "to": j.To, "states": j.States, "reason": j.Reason}})
	return j, err
}

const jobColumns = `j.id, j.tenant_id, COALESCE(j.endpoint_id, ''), COALESCE(j.subscription_id, ''), j.from_time, j.to_time,
	j.states, j.status, j.matched, j.reason, j.created_by, j.created_at, j.started_at, j.finished_at, j.error,
	(SELECT count(*) FROM replay_job_items i WHERE i.job_id = j.id AND i.outcome <> 'skipped'),
	(SELECT count(*) FROM replay_job_items i WHERE i.job_id = j.id AND i.outcome = 'skipped')`

func scanJob(row pgx.Row) (Job, error) {
	var j Job
	err := row.Scan(&j.ID, &j.TenantID, &j.EndpointID, &j.SubscriptionID, &j.From, &j.To, &j.States, &j.Status,
		&j.Matched, &j.Reason, &j.CreatedBy, &j.CreatedAt, &j.StartedAt, &j.FinishedAt, &j.Error, &j.Replayed, &j.Skipped)
	if errors.Is(err, pgx.ErrNoRows) {
		return Job{}, store.ErrNotFound
	}
	return j, err
}

// Get reads one job.
func Get(ctx context.Context, q store.Querier, id string) (Job, error) {
	return scanJob(q.QueryRow(ctx, `SELECT `+jobColumns+` FROM replay_jobs j WHERE j.id = $1`, id))
}

// Filter selects jobs for List.
type Filter struct {
	TenantID string
	Status   string
	Before   time.Time // created before (paging); zero: no bound
	Limit    int
}

// List lists jobs, newest first.
func List(ctx context.Context, q store.Querier, f Filter) ([]Job, error) {
	limit := f.Limit
	if limit <= 0 || limit > 500 {
		limit = 50
	}
	before := f.Before
	if before.IsZero() {
		before = time.Date(9999, 1, 1, 0, 0, 0, 0, time.UTC)
	}
	rows, err := q.Query(ctx, `SELECT `+jobColumns+` FROM replay_jobs j
		WHERE ($1 = '' OR j.tenant_id = $1) AND ($2 = '' OR j.status = $2) AND j.created_at < $3
		ORDER BY j.created_at DESC, j.id LIMIT $4`, f.TenantID, f.Status, before, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Job
	for rows.Next() {
		j, err := scanJob(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, j)
	}
	return out, rows.Err()
}

// Cancel stops an open job: relay-jobs sends nothing more for it (an item in flight completes).
func Cancel(ctx context.Context, tx *store.Tx, id, reason string) (Job, error) {
	j, err := scanJob(tx.QueryRow(ctx, `SELECT `+jobColumns+` FROM replay_jobs j WHERE j.id = $1 FOR UPDATE OF j`, id))
	if err != nil {
		return Job{}, err
	}
	if !j.Open() {
		return Job{}, fmt.Errorf("job %s is %s: %w", id, j.Status, ErrNotOpen)
	}
	now := clock.Now()
	if _, err := tx.Exec(ctx, `UPDATE replay_jobs SET status = $2, finished_at = $3, error = $4 WHERE id = $1`,
		id, Cancelled, now, "cancelled: "+reason); err != nil {
		return Job{}, err
	}
	j.Status, j.FinishedAt, j.Error = Cancelled, &now, "cancelled: "+reason
	err = tx.Emit(ctx, "replay_job.updated", store.Change{Tenant: j.TenantID, Aggregate: "replay_job", ID: j.ID,
		Data: map[string]any{"status": Cancelled, "reason": reason}})
	return j, err
}

// Item is what a job did with one delivery.
type Item struct {
	DeliveryID string
	Seq        int64
	Outcome    string // a delivery.Class, or "skipped"
	Status     int
	Note       string
	DoneAt     time.Time
}

// Items lists a job's items in delivery order, after seq.
func Items(ctx context.Context, q store.Querier, id string, after int64, limit int) ([]Item, error) {
	if limit <= 0 || limit > 1000 {
		limit = 200
	}
	rows, err := q.Query(ctx, `SELECT delivery_id, seq, outcome, COALESCE(status_code, 0), note, done_at
		FROM replay_job_items WHERE job_id = $1 AND seq > $2 ORDER BY seq LIMIT $3`, id, after, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Item
	for rows.Next() {
		var it Item
		if err := rows.Scan(&it.DeliveryID, &it.Seq, &it.Outcome, &it.Status, &it.Note, &it.DoneAt); err != nil {
			return nil, err
		}
		out = append(out, it)
	}
	return out, rows.Err()
}
