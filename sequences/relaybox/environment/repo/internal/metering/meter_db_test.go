package metering

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/testdb"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/sealbox"
)

type finance struct {
	codes []int
	got   []delivery.Request
}

func (f *finance) Send(_ context.Context, r delivery.Request) delivery.Result {
	f.got = append(f.got, r)
	code := 200
	if len(f.codes) > 0 {
		code, f.codes = f.codes[0], f.codes[1:]
	}
	return delivery.Result{Status: code, Header: http.Header{}}
}

// dispatched logs n dispatches of kind for a tenant at a time, with deliveries and events behind them.
func dispatched(t *testing.T, pool *pgxpool.Pool, tenant, kind string, at time.Time, n int) {
	t.Helper()
	ctx := context.Background()
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		for i := 0; i < n; i++ {
			id := tenant + "-" + kind + "-" + at.Format("150405") + "-" + string(rune('a'+i))
			if _, err := tx.Exec(ctx, `INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source, correlation_id)
				VALUES ($1, $2, 'order.paid', '{"amount": 100}', $3, $3, '', '')`, "evt-"+id, tenant, at); err != nil {
				return err
			}
			if _, err := tx.Exec(ctx, `INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt,
					next_attempt_at, created_at, updated_at)
				VALUES ($1, $2, $3, 'sub-'||$2, 'ep-'||$2, 'pending', 1, $4, $4, $4)`, "dlv-"+id, tenant, "evt-"+id, at); err != nil {
				return err
			}
			if _, err := tx.Exec(ctx, `INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at)
				VALUES ($1, $2, $3, 'dispatcher-1', $4)`, tenant, "dlv-"+id, kind, at); err != nil {
				return err
			}
		}
		return nil
	}); err != nil {
		t.Fatal(err)
	}
}

func meterWorld(t *testing.T, pool *pgxpool.Pool, tenants ...string) {
	t.Helper()
	t.Setenv(sealbox.KeyEnv, strings.Repeat("cd", 32))
	ctx := context.Background()
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO plans (name, weight, description, created_at) VALUES ('basic', 1, '', $1)`,
			testdb.Epoch); err != nil {
			return err
		}
		for _, id := range tenants {
			if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: id, Name: id, Plan: "basic"}); err != nil {
				return err
			}
			if _, err := store.CreateEndpoint(ctx, tx, store.Endpoint{ID: "ep-" + id, TenantID: id, URL: "http://127.0.0.1:1/",
				RetryTier: "standard"}, "whsec_x"); err != nil {
				return err
			}
			if _, err := tx.Exec(ctx, `INSERT INTO subscriptions (id, tenant_id, endpoint_id, created_at, updated_at)
				VALUES ('sub-'||$1, $1, 'ep-'||$1, $2, $2)`, id, testdb.Epoch); err != nil {
				return err
			}
		}
		return nil
	}); err != nil {
		t.Fatal(err)
	}
}

func TestMeterCountsClosesAndExportsOnce(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	meterWorld(t, pool, "t-a", "t-b")
	day1 := time.Date(2026, 1, 13, 15, 0, 0, 0, time.UTC)
	day2 := time.Date(2026, 1, 14, 23, 30, 0, 0, time.UTC)
	dispatched(t, pool, "t-a", "first", day1, 3)
	dispatched(t, pool, "t-a", "retry", day1, 2)
	dispatched(t, pool, "t-b", "first", day1, 1)
	dispatched(t, pool, "t-b", "release", day2, 2)

	m := &Meter{Pool: pool, Batch: 2, Grace: 2 * time.Hour}
	for {
		n, err := m.Step(ctx)
		if err != nil {
			t.Fatal(err)
		}
		if n == 0 {
			break
		}
	}
	days, err := List(ctx, pool, "", Day(day1), Day(day2))
	if err != nil || len(days) != 3 {
		t.Fatalf("usage days: %d, %v", len(days), err)
	}
	totals := Totals(days)
	if a := totals["t-a"]; a.FirstAttempts != 3 || a.Retries != 2 || a.PayloadBytes == 0 {
		t.Fatalf("t-a: %+v", a)
	}
	if b := totals["t-b"]; b.FirstAttempts != 1 || b.Releases != 2 {
		t.Fatalf("t-b: %+v", b)
	}

	// Platform time: 2026-01-15T01:00Z (the platform clock only moves forward). Day 1 is past its grace;
	// day 2 ended an hour ago.
	clock.Use(time.Date(2026, 1, 15, 1, 0, 0, 0, time.UTC))
	closed, err := m.Close(ctx)
	if err != nil || len(closed) != 1 || !closed[0].Equal(Day(day1)) {
		t.Fatalf("closed %v, %v", closed, err)
	}
	// A late row for the closed day goes to the next open day; the closed day does not change.
	dispatched(t, pool, "t-a", "first", day1.Add(time.Hour), 1)
	if _, err := m.Step(ctx); err != nil {
		t.Fatal(err)
	}
	d1, _ := List(ctx, pool, "t-a", Day(day1), Day(day1))
	d2, _ := List(ctx, pool, "t-a", Day(day2), Day(day2))
	if d1[0].FirstAttempts != 3 || len(d2) != 1 || d2[0].FirstAttempts != 1 {
		t.Fatalf("late row: day 1 %+v, day 2 %+v", d1, d2)
	}

	made, err := m.Prepare(ctx)
	if err != nil || len(made) != 1 || made[0].Dispatches != 6 || made[0].Tenants != 2 {
		t.Fatalf("prepared %+v, %v", made, err)
	}
	fin := &finance{codes: []int{503}}
	if n, err := m.Ship(ctx, fin, Finance{URL: "http://finance/usage", Secret: "whsec_fin"}); err != nil || n != 0 {
		t.Fatalf("first ship: %d, %v", n, err)
	}
	// Retried after the backoff, not before.
	if n, _ := m.Ship(ctx, fin, Finance{URL: "http://finance/usage", Secret: "whsec_fin"}); n != 0 || len(fin.got) != 1 {
		t.Fatalf("shipped again inside the backoff: %d sends", len(fin.got))
	}
	clock.Use(time.Date(2026, 1, 15, 1, 3, 0, 0, time.UTC))
	if n, err := m.Ship(ctx, fin, Finance{URL: "http://finance/usage", Secret: "whsec_fin"}); err != nil || n != 1 {
		t.Fatalf("retry: %d, %v", n, err)
	}
	last := fin.got[len(fin.got)-1]
	if last.EventType != "usage.day_closed" || last.Secret != "whsec_fin" || last.Attempt != 2 {
		t.Fatalf("request %+v", last)
	}
	exports, err := ListExports(ctx, pool, Day(day1), Day(day2))
	if err != nil || len(exports) != 1 || exports[0].Status != "acknowledged" || exports[0].Attempts != 2 {
		t.Fatalf("exports %+v, %v", exports, err)
	}
	// Nothing more to send.
	if n, _ := m.Ship(ctx, fin, Finance{URL: "http://finance/usage", Secret: "whsec_fin"}); n != 0 {
		t.Fatal("an acknowledged day was sent again")
	}
	lag, err := Lag(ctx, pool)
	if err != nil || lag["dispatch_log"] != 0 {
		t.Fatalf("lag %v, %v", lag, err)
	}
}

func TestRecountRebuildsAnOpenDayOnly(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	meterWorld(t, pool, "t-a")
	day := time.Date(2026, 1, 20, 10, 0, 0, 0, time.UTC)
	dispatched(t, pool, "t-a", "first", day, 4)
	m := &Meter{Pool: pool}
	if _, err := m.Step(ctx); err != nil {
		t.Fatal(err)
	}
	// Counts in doubt: someone's bug doubled them.
	if _, err := pool.Exec(ctx, `UPDATE usage_days SET first_attempts = first_attempts * 2`); err != nil {
		t.Fatal(err)
	}
	var got []UsageDay
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		var err error
		got, err = Recount(ctx, tx, day)
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got[0].FirstAttempts != 4 {
		t.Fatalf("recounted %+v", got)
	}
	clock.Use(time.Date(2026, 1, 22, 0, 0, 0, 0, time.UTC))
	if _, err := m.Close(ctx); err != nil {
		t.Fatal(err)
	}
	err := store.InTx(ctx, pool, func(tx *store.Tx) error { _, err := Recount(ctx, tx, day); return err })
	if !errors.Is(err, ErrClosed) {
		t.Fatalf("recounting a closed day: %v", err)
	}
}
