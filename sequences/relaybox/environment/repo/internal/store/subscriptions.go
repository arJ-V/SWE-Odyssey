package store

import (
	"context"
	"fmt"
	"strings"
	"time"

	"relaybox.invalid/relay/pkg/clock"
)

// Subscription sends a tenant's events to one of its endpoints.
type Subscription struct {
	ID          string
	TenantID    string
	EndpointID  string
	Description string
	Paused      bool
	Version     int64
	CreatedAt   time.Time
	UpdatedAt   time.Time
}

const subscriptionColumns = `id, tenant_id, endpoint_id, description, paused, version, created_at, updated_at`

func scanSubscription(row interface{ Scan(...any) error }) (Subscription, error) {
	var s Subscription
	err := row.Scan(&s.ID, &s.TenantID, &s.EndpointID, &s.Description, &s.Paused, &s.Version, &s.CreatedAt, &s.UpdatedAt)
	return s, notFound(err)
}

// CreateSubscription stores a new subscription.
func CreateSubscription(ctx context.Context, tx *Tx, s Subscription) (Subscription, error) {
	now := clock.Now()
	s.Version, s.CreatedAt, s.UpdatedAt = 1, now, now
	_, err := tx.Exec(ctx, `INSERT INTO subscriptions (id, tenant_id, endpoint_id, description, paused, version,
			created_at, updated_at)
		VALUES ($1, $2, $3, $4, $5, 1, $6, $6)`, s.ID, s.TenantID, s.EndpointID, s.Description, s.Paused, now)
	if err != nil {
		return Subscription{}, err
	}
	err = tx.Emit(ctx, "subscription.created", Change{Tenant: s.TenantID, Aggregate: "subscription", ID: s.ID,
		Version: 1, Data: map[string]any{"endpoint_id": s.EndpointID}})
	return s, err
}

// GetSubscription reads one live (not deleted) subscription.
func GetSubscription(ctx context.Context, q Querier, id string) (Subscription, error) {
	return scanSubscription(q.QueryRow(ctx, `SELECT `+subscriptionColumns+` FROM subscriptions
		WHERE id = $1 AND deleted_at IS NULL`, id))
}

// ListSubscriptions lists a tenant's live subscriptions by id, after `after`.
func ListSubscriptions(ctx context.Context, q Querier, tenant, after string, limit int) ([]Subscription, error) {
	rows, err := q.Query(ctx, `SELECT `+subscriptionColumns+` FROM subscriptions
		WHERE tenant_id = $1 AND deleted_at IS NULL AND id > $2 ORDER BY id LIMIT $3`, tenant, after, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Subscription
	for rows.Next() {
		s, err := scanSubscription(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, s)
	}
	return out, rows.Err()
}

// UpdateSubscription writes the named columns of s (from the request's update mask, internal/api
// mask.go), touches the subscription and records the change, all in tx.
func UpdateSubscription(ctx context.Context, tx *Tx, s Subscription, columns []string) (Subscription, error) {
	values := map[string]any{"description": s.Description, "paused": s.Paused, "endpoint_id": s.EndpointID}
	sets, args := []string{}, []any{s.ID}
	for _, c := range columns {
		v, ok := values[c]
		if !ok {
			return Subscription{}, fmt.Errorf("subscriptions has no settable column %q", c)
		}
		args = append(args, v)
		sets = append(sets, fmt.Sprintf("%s = $%d", c, len(args)))
	}
	if len(sets) > 0 {
		tag, err := tx.Exec(ctx, `UPDATE subscriptions SET `+strings.Join(sets, ", ")+`
			WHERE id = $1 AND deleted_at IS NULL`, args...)
		if err != nil {
			return Subscription{}, err
		}
		if tag.RowsAffected() == 0 {
			return Subscription{}, ErrNotFound
		}
	}
	version, err := tx.Touch(ctx, "subscription", s.ID)
	if err != nil {
		return Subscription{}, err
	}
	if err := tx.Emit(ctx, "subscription.updated", Change{Tenant: s.TenantID, Aggregate: "subscription", ID: s.ID,
		Version: version, Data: map[string]any{"fields": columns}}); err != nil {
		return Subscription{}, err
	}
	return GetSubscription(ctx, tx, s.ID)
}

// DeleteSubscription ends a subscription: events ingested from now on get no delivery for it.
func DeleteSubscription(ctx context.Context, tx *Tx, s Subscription) error {
	tag, err := tx.Exec(ctx, `UPDATE subscriptions SET deleted_at = $2 WHERE id = $1 AND deleted_at IS NULL`,
		s.ID, clock.Now())
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	version, err := tx.Touch(ctx, "subscription", s.ID)
	if err != nil {
		return err
	}
	return tx.Emit(ctx, "subscription.deleted", Change{Tenant: s.TenantID, Aggregate: "subscription", ID: s.ID,
		Version: version})
}
