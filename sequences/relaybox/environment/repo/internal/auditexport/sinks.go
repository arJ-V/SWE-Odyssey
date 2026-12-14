// Package auditexport is relay-audit-export (ADR 0013): it ships each tenant's audit trail
// (audit_log, ADR 0001) to the tenant's SIEM. A sink is a URL, a format and a token; the exporter
// posts batches in audit_log seq order through the Sender (ADR 0003), signed with the sink's token,
// and moves the sink's acknowledged seq only when the SIEM answers 2xx, so every change reaches the
// SIEM, once per acknowledgement. Values that are secrets are redacted before they leave
// (redact.go).
package auditexport

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"net/url"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/sealbox"
)

// Formats a sink may take.
var Formats = []string{"jsonl", "cef"}

// Sink is one SIEM destination of a tenant.
type Sink struct {
	ID         string
	TenantID   string
	URL        string
	Format     string
	Aggregates []string // only entries of these aggregates; empty: all the tenant's
	AckedSeq   int64
	Failures   int
	LastError  string
	LastTryAt  *time.Time
	LastAckAt  *time.Time
	CreatedAt  time.Time
	DeletedAt  *time.Time
}

// Live reports whether the exporter still ships to the sink.
func (s Sink) Live() bool { return s.DeletedAt == nil }

// Spec is what Create needs.
type Spec struct {
	TenantID   string
	URL        string
	Format     string
	Aggregates []string
	// From is where the sink starts: "now" (default; only changes from here on) or "beginning"
	// (the tenant's whole trail).
	From string
}

// Aggregates a sink may filter on: those audit_log holds for a tenant.
var knownAggregates = map[string]bool{"event": true, "tenant": true, "endpoint": true, "subscription": true,
	"key": true, "replay_job": true, "import": true, "audit_sink": true}

func validate(s Spec) (Spec, error) {
	u, err := url.Parse(s.URL)
	if err != nil || (u.Scheme != "https" && u.Scheme != "http") || u.Host == "" {
		return s, fmt.Errorf("url %q: an http(s) URL", s.URL)
	}
	if s.Format == "" {
		s.Format = "jsonl"
	}
	ok := false
	for _, f := range Formats {
		ok = ok || f == s.Format
	}
	if !ok {
		return s, fmt.Errorf("format %q: one of %s", s.Format, strings.Join(Formats, ", "))
	}
	seen := map[string]bool{}
	aggs := []string{}
	for _, a := range s.Aggregates {
		a = strings.TrimSpace(a)
		if a == "" || seen[a] {
			continue
		}
		if !knownAggregates[a] {
			return s, fmt.Errorf("aggregate %q is not one the audit trail holds", a)
		}
		seen[a] = true
		aggs = append(aggs, a)
	}
	sort.Strings(aggs)
	s.Aggregates = aggs
	switch s.From {
	case "", "now", "beginning":
	default:
		return s, fmt.Errorf("from %q: now or beginning", s.From)
	}
	return s, nil
}

func newToken() string {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return "ast_" + base64.RawURLEncoding.EncodeToString(b)
}

// Create adds a sink and returns it with its token, which is shown once.
func Create(ctx context.Context, tx *store.Tx, s Spec) (Sink, string, error) {
	s, err := validate(s)
	if err != nil {
		return Sink{}, "", err
	}
	if _, err := store.GetTenant(ctx, tx, s.TenantID); err != nil {
		return Sink{}, "", err
	}
	var live int
	if err := tx.QueryRow(ctx, `SELECT count(*) FROM audit_sinks WHERE tenant_id = $1 AND deleted_at IS NULL`, s.TenantID).
		Scan(&live); err != nil {
		return Sink{}, "", err
	}
	if live >= 5 {
		return Sink{}, "", errors.New("a tenant has at most 5 sinks")
	}
	var start int64
	if s.From != "beginning" {
		if err := tx.QueryRow(ctx, `SELECT COALESCE(max(seq), 0) FROM audit_log WHERE tenant_id = $1`, s.TenantID).
			Scan(&start); err != nil {
			return Sink{}, "", err
		}
	}
	sink := Sink{ID: "snk_" + strings.ReplaceAll(uuid.NewString(), "-", "")[:16], TenantID: s.TenantID, URL: s.URL,
		Format: s.Format, Aggregates: s.Aggregates, AckedSeq: start, CreatedAt: clock.Now()}
	token := newToken()
	key, err := sealbox.Key()
	if err != nil {
		return Sink{}, "", err
	}
	sealed, err := sealbox.Seal(key, "audit_sinks", sink.TenantID, sink.ID, []byte(token))
	if err != nil {
		return Sink{}, "", err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO audit_sinks (id, tenant_id, url, format, aggregates, token_sealed, token_key_id,
			created_at)
		VALUES ($1, $2, $3, $4, $5, $6, 'k1', $7)`, sink.ID, sink.TenantID, sink.URL, sink.Format, sink.Aggregates,
		sealed, sink.CreatedAt); err != nil {
		return Sink{}, "", err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO audit_sink_state (sink_id, acked_seq) VALUES ($1, $2)`, sink.ID,
		sink.AckedSeq); err != nil {
		return Sink{}, "", err
	}
	err = tx.Emit(ctx, "audit_sink.created", store.Change{Tenant: sink.TenantID, Aggregate: "audit_sink", ID: sink.ID,
		Data: map[string]any{"url": sink.URL, "format": sink.Format, "aggregates": sink.Aggregates, "from": s.From}})
	return sink, token, err
}

const sinkColumns = `s.id, s.tenant_id, s.url, s.format, s.aggregates, COALESCE(t.acked_seq, 0), COALESCE(t.failures, 0),
	COALESCE(t.last_error, ''), t.last_try_at, t.last_ack_at, s.created_at, s.deleted_at`

const sinkFrom = `audit_sinks s LEFT JOIN audit_sink_state t ON t.sink_id = s.id`

func scanSink(row pgx.Row) (Sink, error) {
	var s Sink
	err := row.Scan(&s.ID, &s.TenantID, &s.URL, &s.Format, &s.Aggregates, &s.AckedSeq, &s.Failures, &s.LastError,
		&s.LastTryAt, &s.LastAckAt, &s.CreatedAt, &s.DeletedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return Sink{}, store.ErrNotFound
	}
	return s, err
}

// Get reads one sink.
func Get(ctx context.Context, q store.Querier, id string) (Sink, error) {
	return scanSink(q.QueryRow(ctx, `SELECT `+sinkColumns+` FROM `+sinkFrom+` WHERE s.id = $1`, id))
}

// List lists a tenant's sinks ("" : every tenant's), live first.
func List(ctx context.Context, q store.Querier, tenant string, withDeleted bool) ([]Sink, error) {
	rows, err := q.Query(ctx, `SELECT `+sinkColumns+` FROM `+sinkFrom+`
		WHERE ($1 = '' OR s.tenant_id = $1) AND ($2 OR s.deleted_at IS NULL)
		ORDER BY s.deleted_at IS NOT NULL, s.tenant_id, s.created_at`, tenant, withDeleted)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Sink
	for rows.Next() {
		s, err := scanSink(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, s)
	}
	return out, rows.Err()
}

// Delete stops shipping to a sink. Its row and batches stay for the record.
func Delete(ctx context.Context, tx *store.Tx, id string) (Sink, error) {
	s, err := scanSink(tx.QueryRow(ctx, `SELECT `+sinkColumns+` FROM `+sinkFrom+` WHERE s.id = $1 FOR UPDATE OF s`, id))
	if err != nil {
		return Sink{}, err
	}
	if !s.Live() {
		return s, nil
	}
	now := clock.Now()
	if _, err := tx.Exec(ctx, `UPDATE audit_sinks SET deleted_at = $2 WHERE id = $1`, id, now); err != nil {
		return Sink{}, err
	}
	s.DeletedAt = &now
	err = tx.Emit(ctx, "audit_sink.deleted", store.Change{Tenant: s.TenantID, Aggregate: "audit_sink", ID: s.ID,
		Data: map[string]any{"acked_seq": s.AckedSeq}})
	return s, err
}

// Token opens a sink's token (the exporter signs each batch with it).
func Token(ctx context.Context, q store.Querier, s Sink) (string, error) {
	var sealed []byte
	if err := q.QueryRow(ctx, `SELECT token_sealed FROM audit_sinks WHERE id = $1`, s.ID).Scan(&sealed); err != nil {
		return "", err
	}
	key, err := sealbox.Key()
	if err != nil {
		return "", err
	}
	plain, err := sealbox.Open(key, "audit_sinks", s.TenantID, s.ID, sealed)
	return string(plain), err
}

// Batch is one batch the exporter shipped (or tried to).
type Batch struct {
	ID       int64
	FirstSeq int64
	LastSeq  int64
	Entries  int
	Outcome  string
	Status   int
	Instance string
	SentAt   time.Time
}

// Batches lists a sink's latest batches, newest first.
func Batches(ctx context.Context, q store.Querier, sink string, limit int) ([]Batch, error) {
	if limit <= 0 || limit > 500 {
		limit = 50
	}
	rows, err := q.Query(ctx, `SELECT id, first_seq, last_seq, entries, outcome, COALESCE(status_code, 0), instance, sent_at
		FROM audit_sink_batches WHERE sink_id = $1 ORDER BY id DESC LIMIT $2`, sink, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Batch
	for rows.Next() {
		var b Batch
		if err := rows.Scan(&b.ID, &b.FirstSeq, &b.LastSeq, &b.Entries, &b.Outcome, &b.Status, &b.Instance, &b.SentAt); err != nil {
			return nil, err
		}
		out = append(out, b)
	}
	return out, rows.Err()
}
