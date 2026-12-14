package console

import (
	"context"
	"errors"
	"fmt"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/testdb"
)

func inTx(t *testing.T, pool *pgxpool.Pool, fn func(tx *store.Tx) error) {
	t.Helper()
	if err := store.InTx(context.Background(), pool, fn); err != nil {
		t.Fatal(err)
	}
}

func seedTenants(t *testing.T, pool *pgxpool.Pool, plan string, weight int, ids ...string) {
	t.Helper()
	ctx := context.Background()
	inTx(t, pool, func(tx *store.Tx) error {
		if _, err := GetPlan(ctx, tx, plan); errors.Is(err, ErrNotFound) {
			if _, err := CreatePlan(ctx, tx, Plan{Name: plan, Weight: weight}); err != nil {
				return err
			}
		}
		for _, id := range ids {
			if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: id, Name: "Tenant " + id, Plan: plan}); err != nil {
				return err
			}
		}
		return nil
	})
}

func outboxKinds(t *testing.T, pool *pgxpool.Pool, aggregate, id string) []string {
	t.Helper()
	rows, err := pool.Query(context.Background(), `SELECT kind FROM outbox_events WHERE aggregate = $1 AND aggregate_id = $2
		ORDER BY seq`, aggregate, id)
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	var out []string
	for rows.Next() {
		var k string
		if err := rows.Scan(&k); err != nil {
			t.Fatal(err)
		}
		out = append(out, k)
	}
	return out
}

func TestKeyLifecycle(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	seedTenants(t, pool, "basic", 1, "t-acme")

	var key Key
	var secret string
	inTx(t, pool, func(tx *store.Tx) error {
		var err error
		key, secret, err = CreateKey(ctx, tx, KeySpec{TenantID: "t-acme", Scopes: []string{"events:write"},
			Description: "checkout service"})
		return err
	})
	found, err := store.KeyBySecret(ctx, pool, secret)
	if err != nil || found.ID != key.ID || found.TenantID != "t-acme" {
		t.Fatalf("KeyBySecret: %+v, %v", found, err)
	}
	var stored string
	if err := pool.QueryRow(ctx, `SELECT secret_hash FROM api_keys WHERE id = $1`, key.ID).Scan(&stored); err != nil {
		t.Fatal(err)
	}
	if stored == secret || stored != store.HashSecret(secret) {
		t.Fatal("the secret is not stored as its hash")
	}

	inTx(t, pool, func(tx *store.Tx) error {
		_, err := SetKeyScopes(ctx, tx, key.ID, []string{"events:write", "deliveries:read"}, "support asked")
		return err
	})
	got, err := GetKey(ctx, pool, key.ID)
	if err != nil || len(got.Scopes) != 2 || got.Scopes[0] != "deliveries:read" {
		t.Fatalf("after scopes: %+v, %v", got, err)
	}

	err = store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := SetKeyScopes(ctx, tx, key.ID, []string{"tenants:admin"}, "")
		return err
	})
	if err == nil {
		t.Fatal("a tenant's key was given a platform-only scope")
	}

	var rolled Key
	var rolledSecret string
	inTx(t, pool, func(tx *store.Tx) error {
		var err error
		rolled, rolledSecret, err = RollKey(ctx, tx, key.ID, "quarterly roll")
		return err
	})
	if _, err := store.KeyBySecret(ctx, pool, secret); !errors.Is(err, store.ErrNotFound) {
		t.Fatalf("the rolled key still authenticates: %v", err)
	}
	if k, err := store.KeyBySecret(ctx, pool, rolledSecret); err != nil || k.ID != rolled.ID {
		t.Fatalf("the new key: %+v, %v", k, err)
	}
	old, _ := GetKey(ctx, pool, key.ID)
	if !old.Revoked() || old.RevokeNote != fmt.Sprintf("quarterly roll (replaced by %s)", rolled.ID) {
		t.Fatalf("old key after roll: %+v", old)
	}

	err = store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := RevokeKey(ctx, tx, key.ID, "again")
		return err
	})
	if !errors.Is(err, ErrRevoked) {
		t.Fatalf("revoking a revoked key: %v", err)
	}

	if kinds := outboxKinds(t, pool, "key", key.ID); len(kinds) != 3 || kinds[0] != "key.created" {
		t.Fatalf("outbox of the old key: %v", kinds)
	}
	live, err := ListKeys(ctx, pool, KeyFilter{TenantID: "t-acme"})
	if err != nil || len(live) != 1 || live[0].ID != rolled.ID {
		t.Fatalf("live keys: %+v, %v", live, err)
	}
	all, err := ListKeys(ctx, pool, KeyFilter{TenantID: "t-acme", IncludeRevoked: true})
	if err != nil || len(all) != 2 {
		t.Fatalf("all keys: %d, %v", len(all), err)
	}
}

func TestCreateKeyForUnknownTenant(t *testing.T) {
	pool := testdb.New(t)
	err := store.InTx(context.Background(), pool, func(tx *store.Tx) error {
		_, _, err := CreateKey(context.Background(), tx, KeySpec{TenantID: "t-nobody", Scopes: []string{"events:write"}})
		return err
	})
	if !errors.Is(err, ErrNotFound) {
		t.Fatalf("got %v, want ErrNotFound", err)
	}
}

func TestListTenantsPagesAndSummaries(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	seedTenants(t, pool, "basic", 1, "t-a", "t-b", "t-c")
	seedTenants(t, pool, "pro", 2, "t-d", "t-e")
	inTx(t, pool, func(tx *store.Tx) error {
		if _, err := SetQuota(ctx, tx, "t-a", 1, 500); err != nil {
			return err
		}
		_, err := SetQuotaNoted(ctx, tx, "t-d", 5, 500, "contract C-1")
		return err
	})

	page1, next, err := ListTenants(ctx, pool, TenantFilter{Limit: 2})
	if err != nil || len(page1) != 2 || next != "t-b" {
		t.Fatalf("page 1: %d, %q, %v", len(page1), next, err)
	}
	page3, next, err := ListTenants(ctx, pool, TenantFilter{Limit: 2, After: "t-d"})
	if err != nil || len(page3) != 1 || page3[0].ID != "t-e" || next != "" {
		t.Fatalf("last page: %+v, %q, %v", page3, next, err)
	}
	noQuota, _, err := ListTenants(ctx, pool, TenantFilter{NoQuota: true})
	if err != nil || len(noQuota) != 3 {
		t.Fatalf("tenants without a quota row: %d, %v", len(noQuota), err)
	}

	d, err := GetTenantDetail(ctx, pool, "t-d")
	if err != nil || !d.HasQuota || d.Weight != 5 || d.QuotaNote != "contract C-1" {
		t.Fatalf("t-d: %+v, %v", d, err)
	}

	sums, err := SummarizePlans(ctx, pool)
	if err != nil {
		t.Fatal(err)
	}
	byPlan := map[string]PlanSummary{}
	for _, s := range sums {
		byPlan[s.Plan] = s
	}
	if s := byPlan["basic"]; s.Tenants != 3 || s.WithQuota != 1 || s.ContractWt != 0 {
		t.Errorf("basic: %+v", s)
	}
	if s := byPlan["pro"]; s.Tenants != 2 || s.WithQuota != 1 || s.ContractWt != 1 {
		t.Errorf("pro: %+v", s)
	}
}

func TestContacts(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	seedTenants(t, pool, "basic", 1, "t-acme")
	inTx(t, pool, func(tx *store.Tx) error {
		_, err := SetContact(ctx, tx, Contact{TenantID: "t-acme", Kind: "security", Email: "sec@acme.example", Name: "SecOps"})
		return err
	})
	inTx(t, pool, func(tx *store.Tx) error {
		_, err := SetContact(ctx, tx, Contact{TenantID: "t-acme", Kind: "security", Email: "soc@acme.example"})
		return err
	})
	contacts, err := ListContacts(ctx, pool, "t-acme")
	if err != nil || len(contacts) != 1 || contacts[0].Email != "soc@acme.example" {
		t.Fatalf("contacts: %+v, %v", contacts, err)
	}
	err = store.InTx(ctx, pool, func(tx *store.Tx) error {
		_, err := SetContact(ctx, tx, Contact{TenantID: "t-acme", Kind: "billing", Email: "Billing <b@acme.example>"})
		return err
	})
	if err == nil {
		t.Fatal("a display-name address was accepted")
	}
	inTx(t, pool, func(tx *store.Tx) error { return RemoveContact(ctx, tx, "t-acme", "security") })
	err = store.InTx(ctx, pool, func(tx *store.Tx) error { return RemoveContact(ctx, tx, "t-acme", "security") })
	if !errors.Is(err, ErrNotFound) {
		t.Fatalf("removing a missing contact: %v", err)
	}
}

func TestDescribePlanKeepsTheWeight(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	seedTenants(t, pool, "pro", 2)
	var p Plan
	inTx(t, pool, func(tx *store.Tx) error {
		var err error
		p, err = DescribePlan(ctx, tx, "pro", "teams with several integrations")
		return err
	})
	if p.Weight != 2 || p.Description != "teams with several integrations" {
		t.Fatalf("plan %+v", p)
	}
	err := store.InTx(ctx, pool, func(tx *store.Tx) error { _, err := DescribePlan(ctx, tx, "nope", "x"); return err })
	if !errors.Is(err, ErrNotFound) {
		t.Fatalf("an unknown plan: %v", err)
	}
	if k := outboxKinds(t, pool, "plan", "pro"); len(k) != 2 || k[1] != "plan.updated" {
		t.Fatalf("outbox %v", k)
	}
}

func TestHistoryAndStaleKeys(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	seedTenants(t, pool, "basic", 1, "t-acme")
	var used, idle Key
	inTx(t, pool, func(tx *store.Tx) error {
		var err error
		if used, _, err = CreateKey(ctx, tx, KeySpec{TenantID: "t-acme", Scopes: []string{"events:write"}}); err != nil {
			return err
		}
		idle, _, err = CreateKey(ctx, tx, KeySpec{TenantID: "t-acme", Scopes: []string{"deliveries:read"}})
		return err
	})
	if _, err := pool.Exec(ctx, `INSERT INTO api_key_usage (key_id, last_used_at, last_method) VALUES ($1, $2, 'Events.Ingest')`,
		used.ID, testdb.Epoch.AddDate(0, 0, 100)); err != nil {
		t.Fatal(err)
	}
	stale, err := StaleKeys(ctx, pool, testdb.Epoch.AddDate(0, 0, 90))
	if err != nil || len(stale) != 1 || stale[0].ID != idle.ID {
		t.Fatalf("stale keys: %+v, %v", stale, err)
	}
	if _, err := History(ctx, pool, "key", used.ID); !errors.Is(err, ErrNoHistory) {
		t.Fatalf("before the change relay ran: %v", err)
	}
	if _, err := pool.Exec(ctx, `INSERT INTO audit_log (outbox_seq, tenant_id, kind, aggregate, aggregate_id, payload, recorded_at)
		SELECT seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at FROM outbox_events WHERE aggregate = 'key'`); err != nil {
		t.Fatal(err)
	}
	changes, err := History(ctx, pool, "key", used.ID)
	if err != nil || len(changes) != 1 || changes[0].Kind != "key.created" || changes[0].Data["scopes"] == nil {
		t.Fatalf("history: %+v, %v", changes, err)
	}
	if _, err := History(ctx, pool, "delivery", "x"); err == nil {
		t.Fatal("history of an aggregate the console does not write")
	}
}

func TestApplyQuotaChangesRecordsEach(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	seedTenants(t, pool, "pro", 2, "t-a", "t-b")
	quotas, err := ListQuotas(ctx, pool)
	if err != nil {
		t.Fatal(err)
	}
	plans, err := PlanWeights(ctx, pool)
	if err != nil {
		t.Fatal(err)
	}
	rows := []QuotaRow{{Line: 2, Tenant: "t-a", Plan: "pro", Weight: 7, MaxInFlight: 400, Note: "contract C-77"},
		{Line: 3, Tenant: "t-b", Plan: "pro", Weight: 2, MaxInFlight: 500}}
	changes, err := DiffQuotas(rows, quotas, plans)
	if err != nil || len(changes) != 2 {
		t.Fatalf("changes %+v, %v", changes, err)
	}
	inTx(t, pool, func(tx *store.Tx) error { return ApplyQuotaChanges(ctx, tx, changes) })
	a, _ := GetQuota(ctx, pool, "t-a")
	if a.Weight != 7 || a.MaxInFlight != 400 || a.Note != "contract C-77" {
		t.Fatalf("t-a %+v", a)
	}
	again, err := ListQuotas(ctx, pool)
	if err != nil {
		t.Fatal(err)
	}
	if changes, _ := DiffQuotas(rows, again, plans); len(changes) != 0 {
		t.Fatalf("applying twice changes more: %+v", changes)
	}
}
