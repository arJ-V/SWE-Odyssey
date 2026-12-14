package store

import (
	"context"
	"time"
)

// Event is one event a product service published.
type Event struct {
	ID            string
	TenantID      string
	Type          string
	Payload       []byte // JSON
	OccurredAt    time.Time
	IngestedAt    time.Time
	Source        string
	CorrelationID string
	LegacySource  string
}

// InsertEvent stores an event and its event.ingested outbox row, from which the fan-out makes
// one delivery per subscription.
func InsertEvent(ctx context.Context, tx *Tx, e Event) error {
	_, err := tx.Exec(ctx, `INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source,
			correlation_id)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8)`,
		e.ID, e.TenantID, e.Type, e.Payload, e.OccurredAt, e.IngestedAt, e.Source, e.CorrelationID)
	if err != nil {
		return err
	}
	return tx.Emit(ctx, "event.ingested", Change{Tenant: e.TenantID, Aggregate: "event", ID: e.ID,
		Data: map[string]string{"type": e.Type}})
}

// GetEvent reads one event.
func GetEvent(ctx context.Context, q Querier, id string) (Event, error) {
	var e Event
	var legacy *string
	err := q.QueryRow(ctx, `SELECT id, tenant_id, type, payload, occurred_at, ingested_at, source, correlation_id,
			legacy_source
		FROM events WHERE id = $1`, id).Scan(&e.ID, &e.TenantID, &e.Type, &e.Payload, &e.OccurredAt,
		&e.IngestedAt, &e.Source, &e.CorrelationID, &legacy)
	if legacy != nil {
		e.LegacySource = *legacy
	}
	return e, notFound(err)
}
