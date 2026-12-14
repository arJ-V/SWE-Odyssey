//go:build integration

package payments_test

// The payments sink's writes against a real Postgres (go test -tags integration, libpq's
// environment pointing at a database the test may create a schema in). The table keeps one row
// per payment id with its latest status by event time, whatever order the events arrive in.

import (
	"context"
	"fmt"
	"math/rand"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kgo"

	avropayments "streamyard/gen/avro/payments"
	"streamyard/internal/deploy"
	"streamyard/internal/payments"
)

// newTestDB returns a pool on a fresh schema built by the repository's migrations, with the
// reference data loaded.
func newTestDB(t *testing.T) *pgxpool.Pool {
	t.Helper()
	if os.Getenv("PGHOST") == "" && os.Getenv("PGDATABASE") == "" {
		t.Skip("no Postgres: set PGHOST/PGDATABASE (libpq environment) to run the integration tests")
	}
	ctx := context.Background()
	schema := fmt.Sprintf("sy_payments_test_%d_%d", os.Getpid(), rand.Intn(1_000_000))
	admin, err := pgxpool.New(ctx, "")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := admin.Exec(ctx, "CREATE SCHEMA "+schema); err != nil {
		admin.Close()
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = admin.Exec(context.Background(), "DROP SCHEMA "+schema+" CASCADE")
		admin.Close()
	})
	cfg, err := pgxpool.ParseConfig("")
	if err != nil {
		t.Fatal(err)
	}
	cfg.ConnConfig.RuntimeParams["search_path"] = schema
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	ms, err := deploy.LoadMigrations(repoRoot)
	if err != nil {
		t.Fatal(err)
	}
	for _, m := range ms {
		if _, err := pool.Exec(ctx, m.SQL); err != nil {
			t.Fatalf("migration %s: %v", m.Name, err)
		}
	}
	seed, err := os.ReadFile(filepath.Join(repoRoot, "db", "seed", "reference.sql"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, string(seed)); err != nil {
		t.Fatal(err)
	}
	return pool
}

func TestCurrenciesAreTheReferenceData(t *testing.T) {
	pool := newTestDB(t)
	got, err := payments.Currencies(context.Background(), pool)
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 2 || !got["EUR"] || !got["GBP"] {
		t.Fatalf("currencies %v, want EUR and GBP (db/seed/reference.sql)", got)
	}
}

type paymentEvents struct {
	t    *testing.T
	reg  schemas
	sink *payments.Sink
	off  int64
}

func newPaymentEvents(t *testing.T) *paymentEvents {
	pool := newTestDB(t)
	reg := testRegistry(t)
	cur, err := payments.Currencies(context.Background(), pool)
	if err != nil {
		t.Fatal(err)
	}
	return &paymentEvents{t: t, reg: reg, sink: &payments.Sink{Pool: pool, Reader: reader(t, reg), Currencies: cur}}
}

func (e *paymentEvents) land(p avropayments.Payment) {
	e.t.Helper()
	e.off++
	rec := &kgo.Record{Topic: "payments.v1", Key: []byte(p.OrderID), Offset: e.off, Value: encode(e.t, e.reg, 104, p)}
	if err := e.sink.Handle(context.Background(), rec); err != nil {
		e.t.Fatalf("landing %s %s: %v", p.PaymentID, p.Status, err)
	}
}

func (e *paymentEvents) ofOrder(id string) []payments.Row {
	e.t.Helper()
	rows, err := payments.OfOrder(context.Background(), e.sink.Pool, id)
	if err != nil {
		e.t.Fatal(err)
	}
	return rows
}

func TestAPaymentsLatestStatusWins(t *testing.T) {
	e := newPaymentEvents(t)
	p := aPayment()
	e.land(p)
	p.Status, p.OccurredAt = avropayments.PaymentStatusCaptured, p.OccurredAt.Add(2*time.Minute)
	p.ThreeDS = true
	e.land(p)
	rows := e.ofOrder("O-40071")
	if len(rows) != 1 {
		t.Fatalf("%d rows, want one per payment id", len(rows))
	}
	r := rows[0]
	if r.Status != "CAPTURED" || !r.OccurredAt.Equal(p.OccurredAt) || !r.ThreeDS {
		t.Fatalf("row %+v, want the captured event", r)
	}
	if r.PSPReference == nil || *r.PSPReference != "psp_8KQ2Z1" || r.Method != "CARD" || r.AmountMinor != 4599 {
		t.Fatalf("row %+v", r)
	}
}

// Payment events of one order are on one partition, but the payment provider's callbacks are not
// always in order: an older event that arrives after a newer one changes nothing.
func TestAnOlderEventArrivingLateChangesNothing(t *testing.T) {
	e := newPaymentEvents(t)
	authorised := aPayment()
	captured := authorised
	captured.Status, captured.OccurredAt = avropayments.PaymentStatusCaptured, authorised.OccurredAt.Add(time.Minute)
	e.land(captured)
	e.land(authorised)
	if got := e.ofOrder("O-40071")[0]; got.Status != "CAPTURED" {
		t.Fatalf("status %s after the older event, want CAPTURED", got.Status)
	}
}

func TestLandingAnEventTwiceIsIdempotent(t *testing.T) {
	e := newPaymentEvents(t)
	p := aPayment()
	for i := 0; i < 3; i++ {
		e.land(p)
	}
	rows := e.ofOrder("O-40071")
	if len(rows) != 1 || rows[0].Status != "AUTHORISED" {
		t.Fatalf("rows %+v", rows)
	}
}

// The amount and currency of a payment are fixed when it is first landed: a later event updates
// its status and provider fields only.
func TestALaterEventKeepsTheAmount(t *testing.T) {
	e := newPaymentEvents(t)
	p := aPayment()
	e.land(p)
	p.Status, p.OccurredAt, p.AmountMinor = avropayments.PaymentStatusCaptured, p.OccurredAt.Add(time.Minute), 4000
	e.land(p)
	got := e.ofOrder("O-40071")[0]
	if got.AmountMinor != 4599 || got.Status != "CAPTURED" {
		t.Fatalf("row %+v", got)
	}
}

func TestOfOrderListsPaymentsInEventTimeOrder(t *testing.T) {
	e := newPaymentEvents(t)
	base := aPayment()
	for i, id := range []string{"P-40091", "P-40092", "P-40093"} {
		p := base
		p.PaymentID = id
		p.OccurredAt = base.OccurredAt.Add(time.Duration(3-i) * time.Minute)
		p.Method = avropayments.PaymentMethodVoucher
		p.PSPReference = nil
		e.land(p)
	}
	other := base
	other.PaymentID, other.OrderID = "P-40099", "O-40099"
	e.land(other)
	rows := e.ofOrder("O-40071")
	if len(rows) != 3 || rows[0].PaymentID != "P-40093" || rows[2].PaymentID != "P-40091" {
		t.Fatalf("rows %+v, want oldest first", rows)
	}
	if rows[0].PSPReference != nil {
		t.Errorf("a voucher payment has no provider reference: %v", *rows[0].PSPReference)
	}
	if got := e.ofOrder("O-40000"); len(got) != 0 {
		t.Fatalf("an order without payments: %+v", got)
	}
}
