package store

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/pkg/clock"
)

// Tx is a transaction that can record changes in the outbox (ADR 0001).
type Tx struct {
	pgx.Tx
	emitted int
}

// InTx runs fn in a transaction and commits it if fn returns nil.
func InTx(ctx context.Context, pool *pgxpool.Pool, fn func(tx *Tx) error) error {
	ptx, err := pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return err
	}
	defer ptx.Rollback(ctx) //nolint:errcheck // after Commit it is a no-op
	if err := fn(&Tx{Tx: ptx}); err != nil {
		return err
	}
	return ptx.Commit(ctx)
}

// Begin starts a transaction the caller commits: the idempotency interceptor's, which handlers
// of idempotent rpcs share through TxFrom.
func Begin(ctx context.Context, pool *pgxpool.Pool) (*Tx, error) {
	ptx, err := pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		return nil, err
	}
	return &Tx{Tx: ptx}, nil
}

type txKey struct{}

// WithTx makes tx the request's transaction.
func WithTx(ctx context.Context, tx *Tx) context.Context {
	return context.WithValue(ctx, txKey{}, tx)
}

// TxFrom is the request's transaction, opened by the idempotency interceptor; nil outside an
// idempotent rpc.
func TxFrom(ctx context.Context) *Tx {
	tx, _ := ctx.Value(txKey{}).(*Tx)
	return tx
}

// Change is what an outbox row says about the changed object.
type Change struct {
	Tenant    string
	Aggregate string // event, tenant, endpoint, subscription, dispatch
	ID        string
	Version   int64
	Data      any
}

// Emit records a change in the outbox, in this transaction. kind must be registered in
// api/events/kinds.yaml. The change relay copies the row into the audit trail and broadcasts
// subscription and endpoint changes; the fan-out turns event.ingested rows into deliveries.
func (t *Tx) Emit(ctx context.Context, kind string, c Change) error {
	payload, err := json.Marshal(map[string]any{
		"aggregate": c.Aggregate, "id": c.ID, "tenant_id": c.Tenant, "version": c.Version, "data": c.Data,
	})
	if err != nil {
		return err
	}
	var tenant any
	if c.Tenant != "" {
		tenant = c.Tenant
	}
	_, err = t.Exec(ctx, `INSERT INTO outbox_events (kind, aggregate, aggregate_id, tenant_id, payload, created_at)
		VALUES ($1, $2, $3, $4, $5, $6)`, kind, c.Aggregate, c.ID, tenant, payload, clock.Now())
	if err != nil {
		return fmt.Errorf("emit %s: %w", kind, err)
	}
	t.emitted++
	return nil
}

// Touch bumps the version of a subscription or an endpoint, in this transaction, and returns
// the new version. Every change to one of them, or to a table that belongs to one, touches it:
// the fan-out stamps each delivery with the versions it read, and a worker reloads its cached
// copy when a job carries a newer version than it has (ADR 0001, "Versioned configuration").
func (t *Tx) Touch(ctx context.Context, aggregate, id string) (int64, error) {
	var sql string
	switch aggregate {
	case "subscription":
		sql = `UPDATE subscriptions SET version = version + 1, updated_at = $2 WHERE id = $1 RETURNING version`
	case "endpoint":
		sql = `UPDATE endpoints SET version = version + 1, updated_at = $2 WHERE id = $1 RETURNING version`
	default:
		return 0, fmt.Errorf("touch: %s has no version", aggregate)
	}
	var version int64
	if err := t.QueryRow(ctx, sql, id, clock.Now()).Scan(&version); err != nil {
		return 0, fmt.Errorf("touch %s %s: %w", aggregate, id, notFound(err))
	}
	return version, nil
}
