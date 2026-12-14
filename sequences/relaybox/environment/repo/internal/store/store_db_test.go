package store_test

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/testdb"
	"relaybox.invalid/relay/pkg/sealbox"
)

func setup(t *testing.T) *pgxpool.Pool {
	t.Helper()
	pool := testdb.New(t)
	t.Setenv(sealbox.KeyEnv, strings.Repeat("3c", 32))
	ctx := context.Background()
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO plans (name, weight, description, created_at) VALUES ('basic', 1, '', $1)`,
			testdb.Epoch); err != nil {
			return err
		}
		_, err := store.CreateTenant(ctx, tx, store.Tenant{ID: "t-acme", Name: "Acme", Plan: "basic"})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	return pool
}

func kinds(t *testing.T, pool *pgxpool.Pool, id string) []string {
	t.Helper()
	rows, err := pool.Query(context.Background(), `SELECT kind FROM outbox_events WHERE aggregate_id = $1 ORDER BY seq`, id)
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	var out []string
	for rows.Next() {
		var k string
		_ = rows.Scan(&k)
		out = append(out, k)
	}
	return out
}

func TestEndpointSecretIsSealedAndOpens(t *testing.T) {
	pool := setup(t)
	ctx := context.Background()
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := store.CreateEndpoint(ctx, tx, store.Endpoint{ID: "ep-1", TenantID: "t-acme", URL: "https://x.example/",
			RetryTier: "standard"}, "whsec_abc")
		return err
	}); err != nil {
		t.Fatal(err)
	}
	var sealed []byte
	if err := pool.QueryRow(ctx, `SELECT secret_sealed FROM endpoints WHERE id = 'ep-1'`).Scan(&sealed); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(sealed), "whsec_abc") {
		t.Fatal("the secret is stored in the clear")
	}
	_, secret, err := store.EndpointSecret(ctx, pool, "ep-1")
	if err != nil || secret != "whsec_abc" {
		t.Fatalf("secret %q, %v", secret, err)
	}
	var breaker string
	if err := pool.QueryRow(ctx, `SELECT state FROM endpoint_breakers WHERE endpoint_id = 'ep-1'`).Scan(&breaker); err != nil ||
		breaker != "closed" {
		t.Fatalf("a new endpoint's breaker: %q, %v", breaker, err)
	}
	if k := kinds(t, pool, "ep-1"); len(k) != 1 || k[0] != "endpoint.created" {
		t.Fatalf("outbox %v", k)
	}
}

func TestSubscriptionChangesAreVersioned(t *testing.T) {
	pool := setup(t)
	ctx := context.Background()
	var sub store.Subscription
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := store.CreateEndpoint(ctx, tx, store.Endpoint{ID: "ep-1", TenantID: "t-acme", URL: "https://x.example/",
			RetryTier: "standard"}, "whsec_abc"); err != nil {
			return err
		}
		var err error
		sub, err = store.CreateSubscription(ctx, tx, store.Subscription{ID: "sub-1", TenantID: "t-acme", EndpointID: "ep-1"})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if sub.Version != 1 {
		t.Fatalf("a new subscription is version 1, not %d", sub.Version)
	}
	var updated store.Subscription
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		sub.Description = "orders"
		var err error
		updated, err = store.UpdateSubscription(ctx, tx, sub, []string{"description"})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if updated.Version != 2 || updated.Description != "orders" {
		t.Fatalf("after an update: %+v", updated)
	}
	err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := store.UpdateSubscription(ctx, tx, sub, []string{"secret"})
		return err
	})
	if err == nil {
		t.Fatal("an unknown column was updated")
	}
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error { return store.DeleteSubscription(ctx, tx, updated) }); err != nil {
		t.Fatal(err)
	}
	err = store.InTx(ctx, pool, func(tx *store.Tx) error { return store.DeleteSubscription(ctx, tx, updated) })
	if !errors.Is(err, store.ErrNotFound) {
		t.Fatalf("deleting twice: %v", err)
	}
	k := kinds(t, pool, "sub-1")
	if len(k) != 3 || k[0] != "subscription.created" || k[2] != "subscription.deleted" {
		t.Fatalf("outbox %v", k)
	}
}

func TestStateGuardRefusesAnIllegalMove(t *testing.T) {
	pool := setup(t)
	ctx := context.Background()
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := store.CreateEndpoint(ctx, tx, store.Endpoint{ID: "ep-1", TenantID: "t-acme", URL: "https://x.example/",
			RetryTier: "standard"}, "whsec_abc"); err != nil {
			return err
		}
		if _, err := store.CreateSubscription(ctx, tx, store.Subscription{ID: "sub-1", TenantID: "t-acme", EndpointID: "ep-1"}); err != nil {
			return err
		}
		return store.InsertEvent(ctx, tx, store.Event{ID: "evt-1", TenantID: "t-acme", Type: "a.b", Payload: []byte("{}"),
			OccurredAt: testdb.Epoch, IngestedAt: testdb.Epoch})
	}); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt,
		next_attempt_at, created_at, updated_at) VALUES ('d-1', 't-acme', 'evt-1', 'sub-1', 'ep-1', 'pending', 1, $1, $1, $1)`,
		testdb.Epoch); err != nil {
		t.Fatal(err)
	}
	for _, s := range []string{"in_flight", "succeeded"} {
		if _, err := pool.Exec(ctx, `UPDATE deliveries SET state = $1 WHERE id = 'd-1'`, s); err != nil {
			t.Fatalf("to %s: %v", s, err)
		}
	}
	_, err := pool.Exec(ctx, `UPDATE deliveries SET state = 'pending' WHERE id = 'd-1'`)
	if err == nil || !strings.Contains(err.Error(), "RB001") {
		t.Fatalf("succeeded to pending: %v", err)
	}
	if _, err := pool.Exec(ctx, `INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt,
		next_attempt_at, created_at, updated_at) VALUES ('d-2', 't-acme', 'evt-1', 'sub-1', 'ep-1', 'dead', 1, $1, $1, $1)`,
		testdb.Epoch); err == nil {
		t.Fatal("a delivery was made dead")
	}
}

func TestKeyBySecret(t *testing.T) {
	pool := setup(t)
	ctx := context.Background()
	if _, err := pool.Exec(ctx, `INSERT INTO api_keys (id, tenant_id, name, secret_hash, scopes, created_at)
		VALUES ('key-1', 't-acme', 'k', $1, '{events:write}', $2), ('key-2', NULL, 'p', $3, '{tenants:admin}', $2)`,
		store.HashSecret("rk_one"), testdb.Epoch, store.HashSecret("rk_two")); err != nil {
		t.Fatal(err)
	}
	k, err := store.KeyBySecret(ctx, pool, "rk_one")
	if err != nil || k.ID != "key-1" || k.TenantID != "t-acme" || !k.HasScope("events:write") || k.HasScope("tenants:admin") {
		t.Fatalf("key %+v, %v", k, err)
	}
	if p, err := store.KeyBySecret(ctx, pool, "rk_two"); err != nil || p.TenantID != "" {
		t.Fatalf("platform key %+v, %v", p, err)
	}
	if _, err := pool.Exec(ctx, `UPDATE api_keys SET revoked_at = $1 WHERE id = 'key-1'`, testdb.Epoch); err != nil {
		t.Fatal(err)
	}
	if _, err := store.KeyBySecret(ctx, pool, "rk_one"); !errors.Is(err, store.ErrNotFound) {
		t.Fatalf("a revoked key: %v", err)
	}
}
