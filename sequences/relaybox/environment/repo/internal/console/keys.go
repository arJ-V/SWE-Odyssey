package console

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// API keys (ADR 0005, ADR 0011). A key is a secret and the scopes it may call; a tenant's key acts
// only on that tenant's objects, a platform key (no tenant) on any. The secret is shown once, by
// CreateKey or RollKey, and stored only as its sha256 (store.HashSecret). Keys are never deleted:
// a revoked key keeps its row, so the audit trail can always name the key that made a change.

// Key is an API key as the console shows it: never its secret.
type Key struct {
	ID          string
	TenantID    string // empty: a platform key
	Name        string
	Description string
	Scopes      []string
	CreatedAt   time.Time
	RevokedAt   *time.Time
	RevokeNote  string
	LastUsedAt  *time.Time
	LastMethod  string
}

// Revoked reports whether the key can no longer authenticate.
func (k Key) Revoked() bool { return k.RevokedAt != nil }

// KeySpec is what CreateKey needs.
type KeySpec struct {
	TenantID    string
	Name        string
	Description string
	Scopes      []string
}

// SecretPrefix starts every API key secret, so a leaked one is recognisable in logs and scanners.
const SecretPrefix = "rk_"

// ErrRevoked is returned for a change to a revoked key.
var ErrRevoked = errors.New("the key is revoked")

const keyColumns = `k.id, COALESCE(k.tenant_id, ''), k.name, k.description, k.scopes, k.created_at, k.revoked_at,
	k.revoke_note, u.last_used_at, COALESCE(u.last_method, '')`

const keyFrom = `api_keys k LEFT JOIN api_key_usage u ON u.key_id = k.id`

func scanKey(row pgx.Row) (Key, error) {
	var k Key
	err := row.Scan(&k.ID, &k.TenantID, &k.Name, &k.Description, &k.Scopes, &k.CreatedAt, &k.RevokedAt,
		&k.RevokeNote, &k.LastUsedAt, &k.LastMethod)
	return k, err
}

// newKeyID is "key-" and 12 hex digits.
func newKeyID() string {
	b := make([]byte, 6)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return "key-" + hex.EncodeToString(b)
}

// NewKeySecret makes a key secret: SecretPrefix and 32 random bytes, base64url.
func NewKeySecret() string {
	b := make([]byte, 32)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return SecretPrefix + base64.RawURLEncoding.EncodeToString(b)
}

// keyName is the short label `relayctl keys list` shows; defaulted from the tenant and the first
// scope when the operator gives none.
func keyName(spec KeySpec) string {
	if strings.TrimSpace(spec.Name) != "" {
		return strings.TrimSpace(spec.Name)
	}
	owner := spec.TenantID
	if owner == "" {
		owner = "platform"
	}
	if len(spec.Scopes) == 0 {
		return owner
	}
	return owner + " " + spec.Scopes[0]
}

// normalizeScopes sorts and de-duplicates a scope list, and checks every scope against the
// catalogue (scopes.go).
func normalizeScopes(scopes []string) ([]string, error) {
	seen := map[string]bool{}
	var out []string
	for _, s := range scopes {
		s = strings.TrimSpace(s)
		if s == "" || seen[s] {
			continue
		}
		if !KnownScope(s) {
			return nil, fmt.Errorf("unknown scope %q (relayctl keys scopes-list shows them)", s)
		}
		seen[s] = true
		out = append(out, s)
	}
	if len(out) == 0 {
		return nil, errors.New("a key needs at least one scope")
	}
	sort.Strings(out)
	return out, nil
}

// CreateKey makes a key and returns it with its secret, which is never readable again.
func CreateKey(ctx context.Context, tx *store.Tx, spec KeySpec) (Key, string, error) {
	scopes, err := normalizeScopes(spec.Scopes)
	if err != nil {
		return Key{}, "", err
	}
	if spec.TenantID != "" {
		if _, err := store.GetTenant(ctx, tx, spec.TenantID); err != nil {
			return Key{}, "", notFound(err)
		}
		for _, s := range scopes {
			if PlatformOnlyScope(s) {
				return Key{}, "", fmt.Errorf("scope %s is for platform keys only, not a tenant's", s)
			}
		}
	}
	if len(spec.Description) > 500 {
		return Key{}, "", errors.New("the description is at most 500 characters")
	}
	k := Key{ID: newKeyID(), TenantID: spec.TenantID, Name: keyName(spec), Description: spec.Description,
		Scopes: scopes, CreatedAt: clock.Now()}
	secret := NewKeySecret()
	var tenant any
	if k.TenantID != "" {
		tenant = k.TenantID
	}
	if _, err := tx.Exec(ctx, `INSERT INTO api_keys (id, tenant_id, name, description, secret_hash, scopes, created_at)
		VALUES ($1, $2, $3, $4, $5, $6, $7)`, k.ID, tenant, k.Name, k.Description, store.HashSecret(secret), k.Scopes,
		k.CreatedAt); err != nil {
		return Key{}, "", err
	}
	err = tx.Emit(ctx, "key.created", store.Change{Tenant: k.TenantID, Aggregate: "key", ID: k.ID,
		Data: map[string]any{"name": k.Name, "scopes": k.Scopes, "description": k.Description}})
	return k, secret, err
}

// GetKey reads one key.
func GetKey(ctx context.Context, q store.Querier, id string) (Key, error) {
	k, err := scanKey(q.QueryRow(ctx, `SELECT `+keyColumns+` FROM `+keyFrom+` WHERE k.id = $1`, id))
	return k, notFound(err)
}

// KeyFilter selects keys for ListKeys.
type KeyFilter struct {
	TenantID       string // empty: every key
	PlatformOnly   bool   // only keys without a tenant
	IncludeRevoked bool
	Scope          string // only keys that carry this scope
}

// ListKeys lists keys, newest first.
func ListKeys(ctx context.Context, q store.Querier, f KeyFilter) ([]Key, error) {
	where := []string{"true"}
	var args []any
	arg := func(v any) string {
		args = append(args, v)
		return fmt.Sprintf("$%d", len(args))
	}
	if f.TenantID != "" {
		where = append(where, "k.tenant_id = "+arg(f.TenantID))
	}
	if f.PlatformOnly {
		where = append(where, "k.tenant_id IS NULL")
	}
	if !f.IncludeRevoked {
		where = append(where, "k.revoked_at IS NULL")
	}
	if f.Scope != "" {
		where = append(where, arg(f.Scope)+" = ANY (k.scopes)")
	}
	rows, err := q.Query(ctx, `SELECT `+keyColumns+` FROM `+keyFrom+` WHERE `+strings.Join(where, " AND ")+
		` ORDER BY k.created_at DESC, k.id`, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Key
	for rows.Next() {
		k, err := scanKey(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, k)
	}
	return out, rows.Err()
}

// lockKey reads a key for update and refuses a revoked one.
func lockKey(ctx context.Context, tx *store.Tx, id string) (Key, error) {
	k, err := scanKey(tx.QueryRow(ctx, `SELECT `+keyColumns+` FROM `+keyFrom+` WHERE k.id = $1 FOR UPDATE OF k`, id))
	if err != nil {
		return Key{}, notFound(err)
	}
	if k.Revoked() {
		return Key{}, fmt.Errorf("key %s: %w", id, ErrRevoked)
	}
	return k, nil
}

// SetKeyScopes replaces a key's scopes. The change is recorded with the scopes before and after and
// the operator's note.
func SetKeyScopes(ctx context.Context, tx *store.Tx, id string, scopes []string, note string) (Key, error) {
	k, err := lockKey(ctx, tx, id)
	if err != nil {
		return Key{}, err
	}
	next, err := normalizeScopes(scopes)
	if err != nil {
		return Key{}, err
	}
	if k.TenantID != "" {
		for _, s := range next {
			if PlatformOnlyScope(s) {
				return Key{}, fmt.Errorf("scope %s is for platform keys only, not a tenant's", s)
			}
		}
	}
	added, removed := diffScopes(k.Scopes, next)
	if len(added) == 0 && len(removed) == 0 {
		return k, nil
	}
	if _, err := tx.Exec(ctx, `UPDATE api_keys SET scopes = $2 WHERE id = $1`, id, next); err != nil {
		return Key{}, err
	}
	k.Scopes = next
	err = tx.Emit(ctx, "key.updated", store.Change{Tenant: k.TenantID, Aggregate: "key", ID: k.ID,
		Data: map[string]any{"scopes": next, "added": added, "removed": removed, "note": note}})
	return k, err
}

// RevokeKey ends a key. Calls with its secret fail from the next request on; its row stays.
func RevokeKey(ctx context.Context, tx *store.Tx, id, note string) (Key, error) {
	k, err := lockKey(ctx, tx, id)
	if err != nil {
		return Key{}, err
	}
	now := clock.Now()
	if _, err := tx.Exec(ctx, `UPDATE api_keys SET revoked_at = $2, revoke_note = $3 WHERE id = $1`, id, now,
		note); err != nil {
		return Key{}, err
	}
	k.RevokedAt, k.RevokeNote = &now, note
	err = tx.Emit(ctx, "key.updated", store.Change{Tenant: k.TenantID, Aggregate: "key", ID: k.ID,
		Data: map[string]any{"revoked": true, "note": note}})
	return k, err
}

// RollKey replaces a key with a new one that has the same tenant, name, description and scopes, and
// revokes the old one in the same transaction: the caller switches to the new secret before its
// next call. It returns the new key and its secret.
func RollKey(ctx context.Context, tx *store.Tx, id, note string) (Key, string, error) {
	old, err := lockKey(ctx, tx, id)
	if err != nil {
		return Key{}, "", err
	}
	next, secret, err := CreateKey(ctx, tx, KeySpec{TenantID: old.TenantID, Name: old.Name,
		Description: old.Description, Scopes: old.Scopes})
	if err != nil {
		return Key{}, "", err
	}
	if note == "" {
		note = "rolled"
	}
	if _, err := RevokeKey(ctx, tx, old.ID, fmt.Sprintf("%s (replaced by %s)", note, next.ID)); err != nil {
		return Key{}, "", err
	}
	return next, secret, nil
}

// diffScopes returns the scopes in next but not in prev, and those in prev but not in next.
func diffScopes(prev, next []string) (added, removed []string) {
	in := func(list []string, s string) bool {
		for _, x := range list {
			if x == s {
				return true
			}
		}
		return false
	}
	for _, s := range next {
		if !in(prev, s) {
			added = append(added, s)
		}
	}
	for _, s := range prev {
		if !in(next, s) {
			removed = append(removed, s)
		}
	}
	sort.Strings(added)
	sort.Strings(removed)
	return added, removed
}

// StaleKeys lists live keys not used since before cutoff (or never used and older than cutoff):
// candidates for revocation in the quarterly key review (docs/runbooks/key-review.md).
func StaleKeys(ctx context.Context, q store.Querier, cutoff time.Time) ([]Key, error) {
	keys, err := ListKeys(ctx, q, KeyFilter{})
	if err != nil {
		return nil, err
	}
	var out []Key
	for _, k := range keys {
		last := k.CreatedAt
		if k.LastUsedAt != nil {
			last = *k.LastUsedAt
		}
		if last.Before(cutoff) {
			out = append(out, k)
		}
	}
	return out, nil
}
