package worker

import (
	"context"
	"strings"
	"testing"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/testdb"
	"relaybox.invalid/relay/pkg/sealbox"
)

func TestCacheReloadsOnANewerVersion(t *testing.T) {
	pool := testdb.New(t)
	t.Setenv(sealbox.KeyEnv, strings.Repeat("5a", 32))
	ctx := context.Background()
	var ep store.Endpoint
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := tx.Exec(ctx, `INSERT INTO plans (name, weight, description, created_at) VALUES ('basic', 1, '', $1)`,
			testdb.Epoch); err != nil {
			return err
		}
		if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: "t-acme", Name: "Acme", Plan: "basic"}); err != nil {
			return err
		}
		var err error
		ep, err = store.CreateEndpoint(ctx, tx, store.Endpoint{ID: "ep-1", TenantID: "t-acme", URL: "https://a.example/",
			RetryTier: "standard"}, "whsec_one")
		return err
	}); err != nil {
		t.Fatal(err)
	}
	c := NewCache(pool)
	got, err := c.Endpoint(ctx, "ep-1", 1)
	if err != nil || got.URL != "https://a.example/" || got.Secret != "whsec_one" {
		t.Fatalf("first load: %+v, %v", got, err)
	}
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		ep.URL = "https://b.example/"
		_, err := store.UpdateEndpoint(ctx, tx, ep, []string{"url"})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if got, _ := c.Endpoint(ctx, "ep-1", 1); got.URL != "https://a.example/" {
		t.Fatalf("a job of version 1 reloaded: %+v", got)
	}
	got, err = c.Endpoint(ctx, "ep-1", 2)
	if err != nil || got.URL != "https://b.example/" || got.Version != 2 {
		t.Fatalf("a job of version 2: %+v, %v", got, err)
	}
}
