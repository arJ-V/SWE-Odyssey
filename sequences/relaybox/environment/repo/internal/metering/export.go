package metering

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"sort"
	"time"

	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// Exports: each closed day goes to finance once, as one signed request through the Sender (ADR 0003:
// the only HTTP client that reaches a receiver), event type "usage.day_closed". Finance verifies it
// with the released Python SDK and answers 2xx; until then the export is retried with backoff.
// Without a finance URL (development) the documents are built and kept pending.

// Finance is where exports go.
type Finance struct {
	URL    string // RELAY_METER_FINANCE_URL
	Secret string // RELAY_METER_FINANCE_SECRET: the signing secret finance verifies with
}

// Sender sends one request (delivery.Sender; tests replace it).
type Sender interface {
	Send(ctx context.Context, r delivery.Request) delivery.Result
}

// Document is what finance receives for one day.
type Document struct {
	Day     string         `json:"day"`
	Tenants []TenantLine   `json:"tenants"`
	Totals  map[string]int `json:"totals"`
}

// TenantLine is one tenant's day in a document.
type TenantLine struct {
	Tenant        string `json:"tenant"`
	FirstAttempts int64  `json:"first_attempts"`
	Retries       int64  `json:"retries"`
	Replays       int64  `json:"replays"`
	Releases      int64  `json:"releases"`
	Probes        int64  `json:"probes"`
	Other         int64  `json:"other"`
	Dispatches    int64  `json:"dispatches"`
	PayloadBytes  int64  `json:"payload_bytes"`
}

// buildDocument makes a day's document from its closed tenant-days, sorted by tenant so the same
// day always gives the same bytes (and checksum).
func buildDocument(day time.Time, days []UsageDay) (Document, []byte, string) {
	doc := Document{Day: day.Format("2006-01-02"), Totals: map[string]int{}}
	sort.Slice(days, func(i, j int) bool { return days[i].Tenant < days[j].Tenant })
	var dispatches int64
	for _, d := range days {
		line := TenantLine{Tenant: d.Tenant, FirstAttempts: d.FirstAttempts, Retries: d.Retries, Replays: d.Replays,
			Releases: d.Releases, Probes: d.Probes, Other: d.Other, Dispatches: d.Total(), PayloadBytes: d.PayloadBytes}
		doc.Tenants = append(doc.Tenants, line)
		dispatches += line.Dispatches
	}
	doc.Totals["tenants"] = len(doc.Tenants)
	doc.Totals["dispatches"] = int(dispatches)
	raw, _ := json.Marshal(doc)
	sum := sha256.Sum256(raw)
	return doc, raw, hex.EncodeToString(sum[:])
}

// Export is one row of usage_exports.
type Export struct {
	ID         string
	Day        time.Time
	Tenants    int
	Dispatches int64
	Checksum   string
	Status     string
	Attempts   int
	LastError  string
	CreatedAt  time.Time
	ExportedAt *time.Time
	AckedAt    *time.Time
}

// Prepare makes the export of every closed day that has none yet.
func (m *Meter) Prepare(ctx context.Context) ([]Export, error) {
	var made []Export
	err := store.InTx(ctx, m.Pool, func(tx *store.Tx) error {
		rows, err := tx.Query(ctx, `SELECT DISTINCT u.day FROM usage_days u
			WHERE u.closed_at IS NOT NULL AND NOT EXISTS (SELECT 1 FROM usage_exports x WHERE x.day = u.day)
			  AND NOT EXISTS (SELECT 1 FROM usage_days o WHERE o.day = u.day AND o.closed_at IS NULL)
			ORDER BY u.day`)
		if err != nil {
			return err
		}
		var dayList []time.Time
		for rows.Next() {
			var d time.Time
			if err := rows.Scan(&d); err != nil {
				rows.Close()
				return err
			}
			dayList = append(dayList, d)
		}
		rows.Close()
		for _, day := range dayList {
			days, err := List(ctx, tx, "", day, day)
			if err != nil {
				return err
			}
			doc, raw, sum := buildDocument(day, days)
			x := Export{ID: "use_" + day.Format("20060102"), Day: day, Tenants: len(doc.Tenants),
				Dispatches: int64(doc.Totals["dispatches"]), Checksum: sum, Status: "pending", CreatedAt: clock.Now()}
			if _, err := tx.Exec(ctx, `INSERT INTO usage_exports (id, day, tenants, dispatches, checksum, document, status, created_at)
				VALUES ($1, $2, $3, $4, $5, $6, 'pending', $7)`, x.ID, day, x.Tenants, x.Dispatches, sum, raw, x.CreatedAt); err != nil {
				return err
			}
			if err := tx.Emit(ctx, "usage.exported", store.Change{Aggregate: "usage", ID: x.ID,
				Data: map[string]any{"day": doc.Day, "tenants": x.Tenants, "dispatches": x.Dispatches, "status": "pending",
					"checksum": sum}}); err != nil {
				return err
			}
			made = append(made, x)
		}
		return nil
	})
	return made, err
}

// backoff is how long after its last failed attempt an export is tried again.
func backoff(attempts int) time.Duration {
	d := time.Minute << min(attempts, 6)
	if d > time.Hour {
		d = time.Hour
	}
	return d
}

// Ship sends every pending export that is due (platform time), oldest first, and records what
// finance answered.
func (m *Meter) Ship(ctx context.Context, sender Sender, fin Finance) (int, error) {
	if fin.URL == "" {
		return 0, nil
	}
	now := clock.Now()
	rows, err := m.Pool.Query(ctx, `SELECT id, day, document, attempts, exported_at FROM usage_exports
		WHERE status = 'pending' ORDER BY day`)
	if err != nil {
		return 0, err
	}
	type due struct {
		id       string
		day      time.Time
		doc      []byte
		attempts int
		last     *time.Time
	}
	var list []due
	for rows.Next() {
		var d due
		if err := rows.Scan(&d.id, &d.day, &d.doc, &d.attempts, &d.last); err != nil {
			rows.Close()
			return 0, err
		}
		if d.last == nil || now.Sub(*d.last) >= backoff(d.attempts) {
			list = append(list, d)
		}
	}
	rows.Close()
	shipped := 0
	for _, d := range list {
		res := sender.Send(ctx, delivery.Request{DeliveryID: d.id, EventID: d.id, EventType: "usage.day_closed",
			Attempt: d.attempts + 1, URL: fin.URL, Secret: fin.Secret, Body: d.doc})
		out := delivery.Classify(res)
		err := store.InTx(ctx, m.Pool, func(tx *store.Tx) error {
			if out.Class == delivery.OK {
				if _, err := tx.Exec(ctx, `UPDATE usage_exports SET status = 'acknowledged', attempts = attempts + 1,
						exported_at = $2, acked_at = $2, last_error = '' WHERE id = $1`, d.id, clock.Now()); err != nil {
					return err
				}
				return tx.Emit(ctx, "usage.exported", store.Change{Aggregate: "usage", ID: d.id,
					Data: map[string]any{"day": d.day.Format("2006-01-02"), "status": "acknowledged"}})
			}
			msg := fmt.Sprintf("%s %d %s", out.Class, out.Status, out.Err)
			if _, err := tx.Exec(ctx, `UPDATE usage_exports SET attempts = attempts + 1, exported_at = $2, last_error = $3
				WHERE id = $1`, d.id, clock.Now(), msg); err != nil {
				return err
			}
			return tx.Emit(ctx, "usage.exported", store.Change{Aggregate: "usage", ID: d.id,
				Data: map[string]any{"day": d.day.Format("2006-01-02"), "status": "pending", "error": msg}})
		})
		if err != nil {
			return shipped, err
		}
		if out.Class == delivery.OK {
			shipped++
		} else {
			m.logf("meter: export %s to finance: %s %d", d.id, out.Class, out.Status)
		}
	}
	return shipped, nil
}

// ListExports lists exports in [from, to].
func ListExports(ctx context.Context, q store.Querier, from, to time.Time) ([]Export, error) {
	rows, err := q.Query(ctx, `SELECT id, day, tenants, dispatches, checksum, status, attempts, last_error, created_at,
			exported_at, acked_at
		FROM usage_exports WHERE day BETWEEN $1 AND $2 ORDER BY day`, from, to)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Export
	for rows.Next() {
		var x Export
		if err := rows.Scan(&x.ID, &x.Day, &x.Tenants, &x.Dispatches, &x.Checksum, &x.Status, &x.Attempts, &x.LastError,
			&x.CreatedAt, &x.ExportedAt, &x.AckedAt); err != nil {
			return nil, err
		}
		out = append(out, x)
	}
	return out, rows.Err()
}
