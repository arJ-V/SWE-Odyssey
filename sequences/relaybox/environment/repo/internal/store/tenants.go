package store

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"time"

	"relaybox.invalid/relay/pkg/clock"
)

// Tenant is a customer of relaybox.
type Tenant struct {
	ID        string
	Name      string
	Plan      string // a row of plans (ADR 0002; console: ADR 0011)
	CreatedAt time.Time
}

// PlanExists reports whether a plan of that name exists (table plans; the console adds plans).
func PlanExists(ctx context.Context, q Querier, plan string) (bool, error) {
	var ok bool
	err := q.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM plans WHERE name = $1)`, plan).Scan(&ok)
	return ok, err
}

// CreateTenant stores a new tenant.
func CreateTenant(ctx context.Context, tx *Tx, t Tenant) (Tenant, error) {
	t.CreatedAt = clock.Now()
	_, err := tx.Exec(ctx, `INSERT INTO tenants (id, name, plan, created_at) VALUES ($1, $2, $3, $4)`,
		t.ID, t.Name, t.Plan, t.CreatedAt)
	if err != nil {
		return Tenant{}, err
	}
	err = tx.Emit(ctx, "tenant.created", Change{Tenant: t.ID, Aggregate: "tenant", ID: t.ID,
		Data: map[string]string{"name": t.Name, "plan": t.Plan}})
	return t, err
}

// GetTenant reads one tenant.
func GetTenant(ctx context.Context, q Querier, id string) (Tenant, error) {
	var t Tenant
	err := q.QueryRow(ctx, `SELECT id, name, plan, created_at FROM tenants WHERE id = $1`, id).
		Scan(&t.ID, &t.Name, &t.Plan, &t.CreatedAt)
	return t, notFound(err)
}

// APIKey is a caller's key: what it may call (scopes) and, for a tenant's key, on whose objects.
type APIKey struct {
	ID       string
	TenantID string // empty: a platform key
	Scopes   []string
}

// HashSecret is how api_keys.secret_hash stores a key: hex sha256 of the secret.
func HashSecret(secret string) string {
	sum := sha256.Sum256([]byte(secret))
	return hex.EncodeToString(sum[:])
}

// KeyBySecret finds the live key with this secret.
func KeyBySecret(ctx context.Context, q Querier, secret string) (APIKey, error) {
	var k APIKey
	var tenant *string
	err := q.QueryRow(ctx, `SELECT id, tenant_id, scopes FROM api_keys
		WHERE secret_hash = $1 AND revoked_at IS NULL`, HashSecret(secret)).Scan(&k.ID, &tenant, &k.Scopes)
	if tenant != nil {
		k.TenantID = *tenant
	}
	return k, notFound(err)
}

// HasScope reports whether the key carries scope.
func (k APIKey) HasScope(scope string) bool {
	for _, s := range k.Scopes {
		if s == scope {
			return true
		}
	}
	return false
}
