// Package importer stores history backfills (Events.Import, ADR 0017). An import is a run of
// batches a tenant sends to load events that happened before it used relaybox: each event is stored
// and fanned out exactly like an ingested one (an event.ingested outbox row in the same
// transaction, ADR 0001), so its deliveries follow every dispatch rule. What differs is the
// budget: an import is paced on its own (pacing.go), so a backfill cannot take the write
// capacity live ingest needs, and its events must say when they happened.
package importer

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// MaxBatch is the most events one Import call may carry.
const MaxBatch = 500

// MaxPayload is the largest event body, as for Ingest.
const MaxPayload = 256 << 10

// An event type is lower-case, dot-separated words, as for Ingest.
var eventType = regexp.MustCompile(`^[a-z0-9_]+(\.[a-z0-9_]+)*$`)

var importID = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`)

// Event is one event of a batch.
type Event struct {
	Type          string
	Payload       string // JSON; empty means {}
	OccurredAt    time.Time
	Source        string
	CorrelationID string
}

// FieldError is a validation error on one field of one event (index -1: the batch itself).
type FieldError struct {
	Index int
	Field string
	Msg   string
}

func (e *FieldError) Error() string {
	if e.Index < 0 {
		return fmt.Sprintf("%s: %s", e.Field, e.Msg)
	}
	return fmt.Sprintf("events[%d].%s: %s", e.Index, e.Field, e.Msg)
}

// PacedError is returned when a batch does not fit the import's budget now.
type PacedError struct {
	ImportID   string
	RetryAfter time.Duration
}

func (e *PacedError) Error() string {
	return fmt.Sprintf("import %s is over its pace; retry in %s", e.ImportID, e.RetryAfter.Round(time.Millisecond))
}

// ErrOtherTenant is returned for an import id that belongs to another tenant.
var ErrOtherTenant = errors.New("the import belongs to another tenant")

// Importer stores import batches.
type Importer struct {
	Pacing Pacing
	// Real is the real-time clock pacing uses (clock.Real; tests replace it).
	Real func() time.Time
}

// New returns an importer with pacing p.
func New(p Pacing) *Importer { return &Importer{Pacing: p, Real: clock.Real} }

// Result is what one batch stored.
type Result struct {
	ImportID string
	EventIDs []string
	Started  bool // this batch started the import
}

// Validate checks a batch without storing it. Every event must say when it happened, at or before
// the platform clock's now: an import is history.
func Validate(events []Event, now time.Time) error {
	if len(events) == 0 {
		return &FieldError{Index: -1, Field: "events", Msg: "empty batch"}
	}
	if len(events) > MaxBatch {
		return &FieldError{Index: -1, Field: "events", Msg: fmt.Sprintf("at most %d per batch", MaxBatch)}
	}
	for i, e := range events {
		if !eventType.MatchString(e.Type) {
			return &FieldError{Index: i, Field: "type", Msg: fmt.Sprintf("%q is not lower-case, dot-separated words", e.Type)}
		}
		payload := e.Payload
		if payload == "" {
			payload = "{}"
		}
		if len(payload) > MaxPayload {
			return &FieldError{Index: i, Field: "payload_json", Msg: "larger than 256 KiB"}
		}
		if !json.Valid([]byte(payload)) {
			return &FieldError{Index: i, Field: "payload_json", Msg: "not JSON"}
		}
		if e.OccurredAt.IsZero() {
			return &FieldError{Index: i, Field: "occurred_at", Msg: "required for an import"}
		}
		if e.OccurredAt.After(now) {
			return &FieldError{Index: i, Field: "occurred_at", Msg: "in the future: an import is history; use Ingest"}
		}
	}
	return nil
}

// NewImportID makes an import id for a caller that gives none.
func NewImportID() string { return "imp-" + uuid.NewString()[:13] }

// Store validates a batch, takes its events from the import's budget and stores them, in tx. A
// batch over the budget stores nothing and returns a *PacedError.
func (im *Importer) Store(ctx context.Context, tx *store.Tx, tenant, id string, events []Event) (Result, error) {
	now := clock.Now()
	if id == "" {
		id = NewImportID()
	}
	if !importID.MatchString(id) {
		return Result{}, &FieldError{Index: -1, Field: "import_id", Msg: "letters, digits, . _ - (at most 64)"}
	}
	if err := Validate(events, now); err != nil {
		return Result{}, err
	}
	if !im.Pacing.valid(len(events)) {
		return Result{}, &FieldError{Index: -1, Field: "events",
			Msg: fmt.Sprintf("a batch of %d is larger than the import burst (%.0f)", len(events), im.Pacing.Burst)}
	}
	real := im.Real()
	var owner string
	var tokens float64
	var refilled time.Time
	started := false
	err := tx.QueryRow(ctx, `SELECT tenant_id, tokens, refilled_at FROM imports WHERE id = $1 FOR UPDATE`, id).
		Scan(&owner, &tokens, &refilled)
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		owner, tokens, refilled, started = tenant, im.Pacing.Burst, real, true
		if _, err := tx.Exec(ctx, `INSERT INTO imports (id, tenant_id, tokens, refilled_at, started_at, last_batch_at)
			VALUES ($1, $2, $3, $4, $5, $5)`, id, tenant, tokens, refilled, now); err != nil {
			return Result{}, err
		}
		if err := tx.Emit(ctx, "import.started", store.Change{Tenant: tenant, Aggregate: "import", ID: id,
			Data: map[string]any{"first_batch": len(events)}}); err != nil {
			return Result{}, err
		}
	case err != nil:
		return Result{}, err
	case owner != tenant:
		return Result{}, ErrOtherTenant
	}
	left, wait := im.Pacing.take(tokens, refilled, real, len(events))
	if wait > 0 {
		return Result{}, &PacedError{ImportID: id, RetryAfter: wait}
	}
	res := Result{ImportID: id, Started: started}
	first, last := events[0].OccurredAt, events[0].OccurredAt
	for _, e := range events {
		payload := e.Payload
		if payload == "" {
			payload = "{}"
		}
		source := e.Source
		if source == "" {
			source = "import:" + id
		}
		ev := store.Event{ID: "evt_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:24], TenantID: tenant, Type: e.Type,
			Payload: []byte(payload), OccurredAt: e.OccurredAt, IngestedAt: now, Source: source,
			CorrelationID: e.CorrelationID}
		if err := store.InsertEvent(ctx, tx, ev); err != nil {
			return Result{}, err
		}
		res.EventIDs = append(res.EventIDs, ev.ID)
		if e.OccurredAt.Before(first) {
			first = e.OccurredAt
		}
		if e.OccurredAt.After(last) {
			last = e.OccurredAt
		}
	}
	_, err = tx.Exec(ctx, `UPDATE imports SET tokens = $2, refilled_at = $3, events = events + $4, batches = batches + 1,
			first_occurred = LEAST(COALESCE(first_occurred, $5), $5), last_occurred = GREATEST(COALESCE(last_occurred, $6), $6),
			last_batch_at = $7
		WHERE id = $1`, id, left, real, len(events), first, last, now)
	return res, err
}

// Import is one import as `relayctl import list` shows it.
type Import struct {
	ID            string
	TenantID      string
	Events        int64
	Batches       int
	FirstOccurred *time.Time
	LastOccurred  *time.Time
	StartedAt     time.Time
	LastBatchAt   time.Time
	Note          string
}

// Idle reports whether no batch came for an hour of platform time: the import is presumably done.
func (i Import) Idle(now time.Time) bool { return now.Sub(i.LastBatchAt) >= time.Hour }

const importColumns = `id, tenant_id, events, batches, first_occurred, last_occurred, started_at, last_batch_at, note`

func scanImport(row interface{ Scan(...any) error }) (Import, error) {
	var i Import
	err := row.Scan(&i.ID, &i.TenantID, &i.Events, &i.Batches, &i.FirstOccurred, &i.LastOccurred, &i.StartedAt,
		&i.LastBatchAt, &i.Note)
	return i, err
}

// List lists imports, newest first (one tenant's, or every tenant's for "").
func List(ctx context.Context, q store.Querier, tenant string, limit int) ([]Import, error) {
	if limit <= 0 || limit > 1000 {
		limit = 100
	}
	rows, err := q.Query(ctx, `SELECT `+importColumns+` FROM imports WHERE ($1 = '' OR tenant_id = $1)
		ORDER BY started_at DESC, id LIMIT $2`, tenant, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Import
	for rows.Next() {
		i, err := scanImport(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, i)
	}
	return out, rows.Err()
}

// Get reads one import.
func Get(ctx context.Context, q store.Querier, id string) (Import, error) {
	i, err := scanImport(q.QueryRow(ctx, `SELECT `+importColumns+` FROM imports WHERE id = $1`, id))
	if errors.Is(err, pgx.ErrNoRows) {
		return Import{}, store.ErrNotFound
	}
	return i, err
}

// Annotate sets an import's note (`relayctl import note`): what the backfill was, for whoever reads
// the list later.
func Annotate(ctx context.Context, tx *store.Tx, id, note string) error {
	tag, err := tx.Exec(ctx, `UPDATE imports SET note = $2 WHERE id = $1`, id, note)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return store.ErrNotFound
	}
	var tenant string
	if err := tx.QueryRow(ctx, `SELECT tenant_id FROM imports WHERE id = $1`, id).Scan(&tenant); err != nil {
		return err
	}
	return tx.Emit(ctx, "import.updated", store.Change{Tenant: tenant, Aggregate: "import", ID: id,
		Data: map[string]any{"note": note}})
}
