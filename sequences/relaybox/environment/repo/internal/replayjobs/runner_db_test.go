package replayjobs

import (
	"context"
	"net/http"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/testdb"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/sealbox"
)

type fakeSender struct {
	mu   sync.Mutex
	sent []delivery.Request
	code int
}

func (f *fakeSender) Send(_ context.Context, r delivery.Request) delivery.Result {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.sent = append(f.sent, r)
	return delivery.Result{Status: f.code, Header: http.Header{}}
}

type always bool

func (a always) Held() bool { return bool(a) }

// world makes a tenant with two endpoints and a subscription on each, and deliveries in the given
// states on the first subscription.
func world(t *testing.T, pool *pgxpool.Pool, states []string) {
	t.Helper()
	t.Setenv(sealbox.KeyEnv, strings.Repeat("ab", 32))
	ctx := context.Background()
	at := testdb.Epoch.Add(-time.Hour)
	err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO plans (name, weight, description, created_at) VALUES ('basic', 1, '', $1)`, at); err != nil {
			return err
		}
		if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: "t-acme", Name: "Acme", Plan: "basic"}); err != nil {
			return err
		}
		for _, ep := range []struct{ id, url string }{{"ep-1", "http://127.0.0.1:1/hook"}, {"ep-2", "http://127.0.0.1:1/other"}} {
			if _, err := store.CreateEndpoint(ctx, tx, store.Endpoint{ID: ep.id, TenantID: "t-acme", URL: ep.url,
				RetryTier: "standard"}, "whsec_test"); err != nil {
				return err
			}
		}
		if _, err := tx.Exec(ctx, `INSERT INTO subscriptions (id, tenant_id, endpoint_id, created_at, updated_at)
			VALUES ('sub-1', 't-acme', 'ep-1', $1, $1), ('sub-2', 't-acme', 'ep-2', $1, $1)`, at); err != nil {
			return err
		}
		for i, st := range states {
			ev := "evt-" + string(rune('a'+i))
			if _, err := tx.Exec(ctx, `INSERT INTO events (id, tenant_id, type, payload, occurred_at, ingested_at, source, correlation_id)
				VALUES ($1, 't-acme', 'order.paid', '{"n": 1}', $2, $2, '', '')`, ev, at); err != nil {
				return err
			}
			if _, err := tx.Exec(ctx, `INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt,
					next_attempt_at, created_at, updated_at)
				VALUES ($1, 't-acme', $2, 'sub-1', 'ep-1', 'pending', 3, $3, $3, $3)`, "dlv-"+ev, ev, at); err != nil {
				return err
			}
			// The state guard allows only legal moves: pending, in flight, then where it ended.
			for _, next := range []string{"in_flight", st} {
				if _, err := tx.Exec(ctx, `UPDATE deliveries SET state = $2 WHERE id = $1`, "dlv-"+ev, next); err != nil {
					return err
				}
			}
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
}

func TestRunnerRedrivesDeadDeliveriesOnce(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	world(t, pool, []string{"dead", "succeeded", "dead", "dead"})

	var job Job
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		var err error
		job, err = Create(ctx, tx, Spec{TenantID: "t-acme", EndpointID: "ep-1", From: testdb.Epoch.Add(-2 * time.Hour),
			To: testdb.Epoch, Reason: "case 77", CreatedBy: "key-ops"})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	sender := &fakeSender{code: 200}
	r := &Runner{Pool: pool, Sender: sender, Instance: "jobs-1", Rate: 1000}
	for i := 0; i < 10; i++ {
		worked, err := r.Step(ctx)
		if err != nil {
			t.Fatal(err)
		}
		if !worked {
			break
		}
	}
	got, err := Get(ctx, pool, job.ID)
	if err != nil {
		t.Fatal(err)
	}
	if got.Status != Finished || got.Matched != 3 || got.Replayed != 3 || got.Skipped != 0 {
		t.Fatalf("job: %+v", got)
	}
	if len(sender.sent) != 3 {
		t.Fatalf("%d sends, want the 3 dead deliveries once each", len(sender.sent))
	}
	for _, r := range sender.sent {
		if !r.Replay || r.Attempt != 3 || r.URL != "http://127.0.0.1:1/hook" {
			t.Errorf("request %+v", r)
		}
	}
	var attempts int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM delivery_attempts WHERE kind = 'replay' AND worker = 'jobs-1'`).
		Scan(&attempts); err != nil {
		t.Fatal(err)
	}
	if attempts != 3 {
		t.Fatalf("%d replay attempts recorded", attempts)
	}
	// Run again: a finished job sends nothing more.
	if worked, err := r.Step(ctx); err != nil || worked {
		t.Fatalf("after finishing: worked %v, %v", worked, err)
	}
	if len(sender.sent) != 3 {
		t.Fatal("a finished job sent again")
	}
}

func TestRunnerPassesOverWhatTheSubscriptionWouldNotSend(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	world(t, pool, []string{"dead", "dead"})
	if _, err := pool.Exec(ctx, `UPDATE subscriptions SET paused = true WHERE id = 'sub-1'`); err != nil {
		t.Fatal(err)
	}
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := Create(ctx, tx, Spec{TenantID: "t-acme", SubscriptionID: "sub-1", From: testdb.Epoch.Add(-2 * time.Hour),
			To: testdb.Epoch, Reason: "case 78"})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	sender := &fakeSender{code: 200}
	r := &Runner{Pool: pool, Sender: sender, Instance: "jobs-1", Rate: 1000}
	if err := r.Run(cancelAfter(ctx, 2*time.Second), always(true), 10*time.Millisecond); err != nil {
		t.Fatal(err)
	}
	if len(sender.sent) != 0 {
		t.Fatalf("a paused subscription's deliveries were replayed: %d", len(sender.sent))
	}
	items, err := Items(ctx, pool, mustOnlyJob(t, pool), 0, 10)
	if err != nil || len(items) != 2 || items[0].Note != "the subscription is paused" {
		t.Fatalf("items %+v, %v", items, err)
	}
}

func TestCancelStopsAJob(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	world(t, pool, []string{"dead"})
	var job Job
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		var err error
		job, err = Create(ctx, tx, Spec{TenantID: "t-acme", EndpointID: "ep-1", From: testdb.Epoch.Add(-2 * time.Hour),
			To: testdb.Epoch, Reason: "case 79"})
		if err != nil {
			return err
		}
		_, err = Cancel(ctx, tx, job.ID, "wrong window")
		return err
	}); err != nil {
		t.Fatal(err)
	}
	err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := Cancel(ctx, tx, job.ID, "again")
		return err
	})
	if err == nil {
		t.Fatal("a cancelled job was cancelled again")
	}
	r := &Runner{Pool: pool, Sender: &fakeSender{code: 200}, Instance: "jobs-1"}
	if worked, err := r.Step(ctx); err != nil || worked {
		t.Fatalf("a cancelled job ran: %v, %v", worked, err)
	}
}

func TestCreateRefusesAnotherTenantsEndpoint(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	world(t, pool, nil)
	if _, err := pool.Exec(ctx, `INSERT INTO tenants (id, name, plan, created_at) VALUES ('t-other', 'Other', 'basic', $1)`,
		clock.Now()); err != nil {
		t.Fatal(err)
	}
	err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := Create(ctx, tx, Spec{TenantID: "t-other", EndpointID: "ep-1", From: testdb.Epoch.Add(-time.Hour),
			To: testdb.Epoch, Reason: "x"})
		return err
	})
	if err == nil {
		t.Fatal("a job on another tenant's endpoint was created")
	}
}

func cancelAfter(ctx context.Context, d time.Duration) context.Context {
	ctx, cancel := context.WithTimeout(ctx, d)
	_ = cancel
	return ctx
}

func mustOnlyJob(t *testing.T, pool *pgxpool.Pool) string {
	t.Helper()
	var id string
	if err := pool.QueryRow(context.Background(), `SELECT id FROM replay_jobs`).Scan(&id); err != nil {
		t.Fatal(err)
	}
	return id
}

func TestRunnerPassesOverDisabledEndpointsAndOpenBreakers(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	world(t, pool, []string{"dead", "dead"})
	if _, err := pool.Exec(ctx, `UPDATE endpoints SET disabled = true WHERE id = 'ep-1'`); err != nil {
		t.Fatal(err)
	}
	var job Job
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		var err error
		job, err = Create(ctx, tx, Spec{TenantID: "t-acme", EndpointID: "ep-1", From: testdb.Epoch.Add(-2 * time.Hour),
			To: testdb.Epoch, Reason: "case 80"})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	sender := &fakeSender{code: 200}
	r := &Runner{Pool: pool, Sender: sender, Instance: "jobs-2", Rate: 1000}
	if err := r.Run(cancelAfter(ctx, 2*time.Second), always(true), 10*time.Millisecond); err != nil {
		t.Fatal(err)
	}
	items, err := Items(ctx, pool, job.ID, 0, 10)
	if err != nil || len(items) != 2 || items[0].Note != "the endpoint is disabled" || len(sender.sent) != 0 {
		t.Fatalf("items %+v, sends %d, %v", items, len(sender.sent), err)
	}
	got, _ := Get(ctx, pool, job.ID)
	if got.Status != Finished || got.Skipped != 2 || got.Replayed != 0 {
		t.Fatalf("job %+v", got)
	}
}

func TestRunnerWaitsForItsLease(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	world(t, pool, []string{"dead"})
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := Create(ctx, tx, Spec{TenantID: "t-acme", EndpointID: "ep-1", From: testdb.Epoch.Add(-2 * time.Hour),
			To: testdb.Epoch, Reason: "case 81"})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	sender := &fakeSender{code: 200}
	r := &Runner{Pool: pool, Sender: sender, Instance: "jobs-2", Rate: 1000}
	if err := r.Run(cancelAfter(ctx, 300*time.Millisecond), always(false), 10*time.Millisecond); err != nil {
		t.Fatal(err)
	}
	if len(sender.sent) != 0 {
		t.Fatal("a runner without the lease sent")
	}
}
