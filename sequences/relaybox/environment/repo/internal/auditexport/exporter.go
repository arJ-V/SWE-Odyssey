package auditexport

import (
	"context"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/metrics"
)

// The exporter: while relay-audit-export holds the audit_export lease, each live sink gets the next
// batch of its tenant's audit trail after its acknowledged seq. A batch is acknowledged when the
// SIEM answers 2xx; then, and only then, the sink's seq moves. A sink that fails is tried again
// after a backoff (real time: it waits on the SIEM, not on business time).

// Sender sends one request (delivery.Sender; tests replace it).
type Sender interface {
	Send(ctx context.Context, r delivery.Request) delivery.Result
}

// Exporter ships audit batches.
type Exporter struct {
	Pool     *pgxpool.Pool
	Sender   Sender
	Instance string
	Batch    int // entries per batch (default 200)
	Real     func() time.Time
	Logf     func(format string, args ...any)
}

var (
	shippedEntries = metrics.Default.Counter("relay_audit_export_entries_total", "Audit entries SIEMs acknowledged.")
	failedBatches  = metrics.Default.Counter("relay_audit_export_failed_batches_total", "Audit batches a SIEM did not acknowledge.")
)

func (x *Exporter) batch() int {
	if x.Batch <= 0 || x.Batch > 1000 {
		return 200
	}
	return x.Batch
}

func (x *Exporter) real() time.Time {
	if x.Real != nil {
		return x.Real()
	}
	return clock.Real()
}

func (x *Exporter) logf(format string, args ...any) {
	if x.Logf != nil {
		x.Logf(format, args...)
	}
}

// retryAfter is how long after its last failed try a sink is tried again.
func retryAfter(failures int) time.Duration {
	if failures <= 0 {
		return 0
	}
	d := 5 * time.Second << min(failures-1, 7)
	if d > 10*time.Minute {
		d = 10 * time.Minute
	}
	return d
}

// entries reads a sink's next entries after its acknowledged seq.
func (x *Exporter) entries(ctx context.Context, s Sink) ([]Entry, error) {
	rows, err := x.Pool.Query(ctx, `SELECT seq, kind, aggregate, aggregate_id, COALESCE(tenant_id, ''), recorded_at,
			COALESCE(payload->'data', 'null'::jsonb)
		FROM audit_log
		WHERE tenant_id = $1 AND seq > $2 AND (cardinality($3::text[]) = 0 OR aggregate = ANY ($3))
		ORDER BY seq LIMIT $4`, s.TenantID, s.AckedSeq, s.Aggregates, x.batch())
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Entry
	for rows.Next() {
		var e Entry
		var data []byte
		if err := rows.Scan(&e.Seq, &e.Kind, &e.Aggregate, &e.ID, &e.TenantID, &e.RecordedAt, &data); err != nil {
			return nil, err
		}
		e.Data = RedactJSON(data)
		out = append(out, e)
	}
	return out, rows.Err()
}

// ShipSink ships one batch to one sink. It reports how many entries the SIEM acknowledged.
func (x *Exporter) ShipSink(ctx context.Context, s Sink) (int, error) {
	if s.Failures > 0 && s.LastTryAt != nil && x.real().Sub(*s.LastTryAt) < retryAfter(s.Failures) {
		return 0, nil
	}
	entries, err := x.entries(ctx, s)
	if err != nil || len(entries) == 0 {
		return 0, err
	}
	body, err := Encode(s.Format, entries)
	if err != nil {
		return 0, err
	}
	token, err := Token(ctx, x.Pool, s)
	if err != nil {
		return 0, fmt.Errorf("sink %s token: %w", s.ID, err)
	}
	first, last := entries[0].Seq, entries[len(entries)-1].Seq
	batchID := fmt.Sprintf("%s-%d-%d", s.ID, first, last)
	res := x.Sender.Send(ctx, delivery.Request{DeliveryID: batchID, EventID: batchID, EventType: "audit.batch",
		Attempt: s.Failures + 1, URL: s.URL, Secret: token, Body: body})
	out := delivery.Classify(res)
	now := x.real()
	var status any
	if out.Status != 0 {
		status = out.Status
	}
	if _, err := x.Pool.Exec(ctx, `INSERT INTO audit_sink_batches (sink_id, first_seq, last_seq, entries, outcome, status_code,
			instance, sent_at)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8)`, s.ID, first, last, len(entries), string(out.Class), status, x.Instance,
		clock.Now()); err != nil {
		return 0, err
	}
	if out.Class != delivery.OK {
		failedBatches.Inc()
		_, err := x.Pool.Exec(ctx, `UPDATE audit_sink_state SET failures = failures + 1, last_error = $2, last_try_at = $3
			WHERE sink_id = $1`, s.ID, fmt.Sprintf("%s %d %s", out.Class, out.Status, out.Err), now)
		return 0, err
	}
	// Move the seq only from where this batch started: if another exporter moved it meanwhile, this
	// batch was a duplicate and the record says so.
	tag, err := x.Pool.Exec(ctx, `UPDATE audit_sink_state SET acked_seq = $2, failures = 0, last_error = '',
			last_try_at = $3, last_ack_at = $4
		WHERE sink_id = $1 AND acked_seq = $5`, s.ID, last, now, clock.Now(), s.AckedSeq)
	if err != nil {
		return 0, err
	}
	if tag.RowsAffected() == 0 {
		x.logf("audit export: sink %s moved past %d meanwhile; batch %s was shipped twice", s.ID, s.AckedSeq, batchID)
		return 0, nil
	}
	shippedEntries.Add(uint64(len(entries)))
	return len(entries), nil
}

// Step ships one batch to every live sink. It reports how many entries were acknowledged.
func (x *Exporter) Step(ctx context.Context) (int, error) {
	sinks, err := List(ctx, x.Pool, "", false)
	if err != nil {
		return 0, err
	}
	total := 0
	for _, s := range sinks {
		n, err := x.ShipSink(ctx, s)
		if err != nil {
			x.logf("audit export: sink %s: %v", s.ID, err)
			continue
		}
		total += n
	}
	return total, nil
}

// Held is what the exporter asks of its lease.
type Held interface{ Held() bool }

// Run ships while lease is held, until ctx ends: immediately again after a batch, every idle
// otherwise.
func (x *Exporter) Run(ctx context.Context, lease Held, idle time.Duration) {
	for ctx.Err() == nil {
		n := 0
		if lease.Held() {
			var err error
			if n, err = x.Step(ctx); err != nil && ctx.Err() == nil {
				x.logf("audit export: %v", err)
			}
		}
		if n == 0 && !clock.Sleep(ctx, idle) {
			return
		}
	}
}
