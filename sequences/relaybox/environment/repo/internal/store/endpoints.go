package store

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"fmt"
	"strings"
	"time"

	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/pkg/sealbox"
)

// Endpoint is where a tenant's webhooks go.
type Endpoint struct {
	ID          string
	TenantID    string
	URL         string
	RetryTier   string
	Description string
	Disabled    bool
	Version     int64
	SecretKeyID string
	CreatedAt   time.Time
	UpdatedAt   time.Time
}

const endpointColumns = `id, tenant_id, url, retry_tier, description, disabled, version, secret_key_id, created_at, updated_at`

func scanEndpoint(row interface{ Scan(...any) error }) (Endpoint, error) {
	var e Endpoint
	err := row.Scan(&e.ID, &e.TenantID, &e.URL, &e.RetryTier, &e.Description, &e.Disabled, &e.Version,
		&e.SecretKeyID, &e.CreatedAt, &e.UpdatedAt)
	return e, notFound(err)
}

// NewSecret makes a signing secret: "whsec_" and 32 random bytes, base64.
func NewSecret() string {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return "whsec_" + base64.RawStdEncoding.EncodeToString(b)
}

// CreateEndpoint stores a new endpoint with its signing secret, sealed (ADR 0008), and its
// breaker (ADR 0004).
func CreateEndpoint(ctx context.Context, tx *Tx, e Endpoint, secret string) (Endpoint, error) {
	key, err := sealbox.Key()
	if err != nil {
		return Endpoint{}, err
	}
	sealed, err := sealbox.Seal(key, "endpoints", e.TenantID, e.ID, []byte(secret))
	if err != nil {
		return Endpoint{}, err
	}
	now := clock.Now()
	e.Version, e.SecretKeyID, e.CreatedAt, e.UpdatedAt = 1, "k1", now, now
	_, err = tx.Exec(ctx, `INSERT INTO endpoints (id, tenant_id, url, retry_tier, description, disabled,
			secret_sealed, secret_key_id, version, created_at, updated_at)
		VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $10)`,
		e.ID, e.TenantID, e.URL, e.RetryTier, e.Description, e.Disabled, sealed, e.SecretKeyID, e.Version, now)
	if err != nil {
		return Endpoint{}, err
	}
	if err := breaker.Init(ctx, tx, e.ID); err != nil {
		return Endpoint{}, err
	}
	err = tx.Emit(ctx, "endpoint.created", Change{Tenant: e.TenantID, Aggregate: "endpoint", ID: e.ID,
		Version: e.Version, Data: map[string]any{"url": e.URL, "retry_tier": e.RetryTier}})
	return e, err
}

// SeedEndpoint stores a development endpoint from db/seed unless it exists (seeds are
// idempotent); true when it was created.
func SeedEndpoint(ctx context.Context, tx *Tx, e Endpoint, secret string) (bool, error) {
	key, err := sealbox.Key()
	if err != nil {
		return false, err
	}
	sealed, err := sealbox.Seal(key, "endpoints", e.TenantID, e.ID, []byte(secret))
	if err != nil {
		return false, err
	}
	now := clock.Now()
	tag, err := tx.Exec(ctx, `INSERT INTO endpoints (id, tenant_id, url, retry_tier, description, disabled,
			secret_sealed, secret_key_id, version, created_at, updated_at)
		VALUES ($1, $2, $3, $4, $5, false, $6, 'k1', 1, $7, $7) ON CONFLICT (id) DO NOTHING`,
		e.ID, e.TenantID, e.URL, e.RetryTier, e.Description, sealed, now)
	if err != nil || tag.RowsAffected() == 0 {
		return false, err
	}
	if err := breaker.Init(ctx, tx, e.ID); err != nil {
		return false, err
	}
	return true, tx.Emit(ctx, "endpoint.created", Change{Tenant: e.TenantID, Aggregate: "endpoint", ID: e.ID,
		Version: 1, Data: map[string]any{"url": e.URL, "retry_tier": e.RetryTier, "seed": true}})
}

// GetEndpoint reads one endpoint (never its secret).
func GetEndpoint(ctx context.Context, q Querier, id string) (Endpoint, error) {
	return scanEndpoint(q.QueryRow(ctx, `SELECT `+endpointColumns+` FROM endpoints WHERE id = $1`, id))
}

// ListEndpoints lists a tenant's endpoints by id, after `after`.
func ListEndpoints(ctx context.Context, q Querier, tenant, after string, limit int) ([]Endpoint, error) {
	rows, err := q.Query(ctx, `SELECT `+endpointColumns+` FROM endpoints
		WHERE tenant_id = $1 AND id > $2 ORDER BY id LIMIT $3`, tenant, after, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Endpoint
	for rows.Next() {
		e, err := scanEndpoint(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, e)
	}
	return out, rows.Err()
}

// UpdateEndpoint writes the named columns of e (from the request's update mask, internal/api
// mask.go), touches the endpoint and records the change.
func UpdateEndpoint(ctx context.Context, tx *Tx, e Endpoint, columns []string) (Endpoint, error) {
	values := map[string]any{"url": e.URL, "retry_tier": e.RetryTier, "description": e.Description, "disabled": e.Disabled}
	sets, args := []string{}, []any{e.ID}
	for _, c := range columns {
		v, ok := values[c]
		if !ok {
			return Endpoint{}, fmt.Errorf("endpoints has no settable column %q", c)
		}
		args = append(args, v)
		sets = append(sets, fmt.Sprintf("%s = $%d", c, len(args)))
	}
	if len(sets) > 0 {
		tag, err := tx.Exec(ctx, `UPDATE endpoints SET `+strings.Join(sets, ", ")+` WHERE id = $1`, args...)
		if err != nil {
			return Endpoint{}, err
		}
		if tag.RowsAffected() == 0 {
			return Endpoint{}, ErrNotFound
		}
	}
	version, err := tx.Touch(ctx, "endpoint", e.ID)
	if err != nil {
		return Endpoint{}, err
	}
	if err := tx.Emit(ctx, "endpoint.updated", Change{Tenant: e.TenantID, Aggregate: "endpoint", ID: e.ID,
		Version: version, Data: map[string]any{"fields": columns}}); err != nil {
		return Endpoint{}, err
	}
	return GetEndpoint(ctx, tx, e.ID)
}

// EndpointSecret opens an endpoint's signing secret.
func EndpointSecret(ctx context.Context, q Querier, id string) (keyID, secret string, err error) {
	var tenant string
	var sealed []byte
	err = q.QueryRow(ctx, `SELECT tenant_id, secret_key_id, secret_sealed FROM endpoints WHERE id = $1`, id).
		Scan(&tenant, &keyID, &sealed)
	if err != nil {
		return "", "", notFound(err)
	}
	key, err := sealbox.Key()
	if err != nil {
		return "", "", err
	}
	plain, err := sealbox.Open(key, "endpoints", tenant, id, sealed)
	if err != nil {
		return "", "", err
	}
	return keyID, string(plain), nil
}
