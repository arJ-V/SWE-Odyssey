package store

import (
	"context"
	"time"

	"relaybox.invalid/relay/pkg/clock"
)

// Versions are the configuration versions a delivery was made with (deliveries.config_versions):
// the fan-out stamps what it read, and a worker reloads anything older than this.
type Versions struct {
	Subscription int64 `json:"subscription"`
	Endpoint     int64 `json:"endpoint"`
}

// Delivery is one event on its way to one subscription's endpoint.
type Delivery struct {
	ID             string
	Seq            int64
	TenantID       string
	EventID        string
	EventType      string
	SubscriptionID string
	EndpointID     string
	State          string // the delivery_state enum (ADR 0002)
	Attempt        int
	NextAttemptAt  time.Time
	Versions       Versions
	LastOutcome    string
	LastStatus     int
	CreatedAt      time.Time
	UpdatedAt      time.Time
}

const deliveryColumns = `d.id, d.seq, d.tenant_id, d.event_id, e.type, d.subscription_id, d.endpoint_id,
	d.state::text, COALESCE(d.attempt, 0), d.next_attempt_at, d.config_versions, COALESCE(d.last_outcome, ''),
	COALESCE(d.last_status, 0), d.created_at, d.updated_at`

func scanDelivery(row interface{ Scan(...any) error }) (Delivery, error) {
	var d Delivery
	err := row.Scan(&d.ID, &d.Seq, &d.TenantID, &d.EventID, &d.EventType, &d.SubscriptionID, &d.EndpointID,
		&d.State, &d.Attempt, &d.NextAttemptAt, &d.Versions, &d.LastOutcome, &d.LastStatus, &d.CreatedAt,
		&d.UpdatedAt)
	return d, notFound(err)
}

// GetDelivery reads one delivery.
func GetDelivery(ctx context.Context, q Querier, id string) (Delivery, error) {
	return scanDelivery(q.QueryRow(ctx, `SELECT `+deliveryColumns+`
		FROM deliveries d JOIN events e ON e.id = d.event_id WHERE d.id = $1`, id))
}

// DeliveryFilter selects deliveries for listing; empty fields match everything.
type DeliveryFilter struct {
	TenantID       string
	SubscriptionID string
	EndpointID     string
	State          string
	AfterSeq       int64
	Limit          int
}

// ListDeliveries lists deliveries in the order they were made.
func ListDeliveries(ctx context.Context, q Querier, f DeliveryFilter) ([]Delivery, error) {
	if f.Limit <= 0 {
		f.Limit = 100
	}
	rows, err := q.Query(ctx, `SELECT `+deliveryColumns+`
		FROM deliveries d JOIN events e ON e.id = d.event_id
		WHERE ($1 = '' OR d.tenant_id = $1) AND ($2 = '' OR d.subscription_id = $2)
		  AND ($3 = '' OR d.endpoint_id = $3) AND ($4 = '' OR d.state::text = $4) AND d.seq > $5
		ORDER BY d.seq LIMIT $6`, f.TenantID, f.SubscriptionID, f.EndpointID, f.State, f.AfterSeq, f.Limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Delivery
	for rows.Next() {
		d, err := scanDelivery(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, d)
	}
	return out, rows.Err()
}

// Attempt is one request made for a delivery.
type Attempt struct {
	DeliveryID string
	Attempt    int
	Kind       string // first, retry, probe, release, replay
	StartedAt  time.Time
	Outcome    string
	Status     int
	Error      string
	Duration   time.Duration
	Worker     string
}

// RecordAttempt appends to delivery_attempts.
func RecordAttempt(ctx context.Context, q Querier, a Attempt) error {
	var status any
	if a.Status != 0 {
		status = a.Status
	}
	_, err := q.Exec(ctx, `INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome,
			status_code, error, duration_ms, worker)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)`, a.DeliveryID, a.Attempt, a.Kind, a.StartedAt, a.Outcome,
		status, a.Error, a.Duration.Milliseconds(), a.Worker)
	return err
}

// FinishDelivery moves a delivery that is in flight to its next state; false when it is no
// longer in flight (another worker finished it first).
func FinishDelivery(ctx context.Context, q Querier, id, state string, next time.Time, outcome string, status int) (bool, error) {
	tag, err := q.Exec(ctx, `UPDATE deliveries SET state = $2, next_attempt_at = $3, last_outcome = $4,
			last_status = $5, lease_owner = NULL, lease_until = NULL, updated_at = $6
		WHERE id = $1 AND state = 'in_flight'`, id, state, next, outcome, status, clock.Now())
	if err != nil {
		return false, err
	}
	return tag.RowsAffected() == 1, nil
}

// DispatchPaused reports whether dispatching is paused (ADR 0002), and why.
func DispatchPaused(ctx context.Context, q Querier) (bool, string, error) {
	var paused bool
	var reason string
	err := q.QueryRow(ctx, `SELECT paused, reason FROM dispatch_control`).Scan(&paused, &reason)
	if err == ErrNotFound || notFound(err) == ErrNotFound {
		return false, "", nil
	}
	return paused, reason, err
}

// ClaimMode is the claim mode dispatching runs in (ADR 0002): the claim_mode row of
// dispatch_settings, "fair" when there is none.
func ClaimMode(ctx context.Context, q Querier) (string, error) {
	var mode string
	err := q.QueryRow(ctx, `SELECT value FROM dispatch_settings WHERE name = 'claim_mode'`).Scan(&mode)
	if notFound(err) == ErrNotFound {
		return "fair", nil
	}
	return mode, err
}

// Setting is a live setting of dispatch_settings (ADR 0002), or def when it has no row.
func Setting(ctx context.Context, q Querier, name, def string) (string, error) {
	var value string
	err := q.QueryRow(ctx, `SELECT value FROM dispatch_settings WHERE name = $1`, name).Scan(&value)
	if notFound(err) == ErrNotFound {
		return def, nil
	}
	return value, err
}

// SetDispatchPaused pauses or resumes dispatching.
func SetDispatchPaused(ctx context.Context, tx *Tx, paused bool, reason string) error {
	_, err := tx.Exec(ctx, `INSERT INTO dispatch_control (id, paused, reason, changed_at) VALUES (true, $1, $2, $3)
		ON CONFLICT (id) DO UPDATE SET paused = EXCLUDED.paused, reason = EXCLUDED.reason, changed_at = EXCLUDED.changed_at`,
		paused, reason, clock.Now())
	if err != nil {
		return err
	}
	kind := "dispatch.resumed"
	if paused {
		kind = "dispatch.paused"
	}
	return tx.Emit(ctx, kind, Change{Aggregate: "dispatch", ID: "dispatch", Data: map[string]string{"reason": reason}})
}
