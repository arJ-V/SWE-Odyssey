package console

import (
	"context"
	"fmt"
	"time"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// Expedite opens a tenant's expedite lane until `until` (platform time; ADR 0014). The tenant
// must have a quota row: the lane is part of its quota.
func Expedite(ctx context.Context, tx *store.Tx, tenant string, until time.Time) (Quota, error) {
	now := clock.Now()
	if !until.After(now) {
		return Quota{}, fmt.Errorf("tenant %s: an expedite lane ends after now (%s)", tenant, now.UTC().Format(time.RFC3339))
	}
	tag, err := tx.Exec(ctx, `UPDATE tenant_quotas SET expedited_until = $2, updated_at = $3 WHERE tenant_id = $1`,
		tenant, until, now)
	if err != nil {
		return Quota{}, err
	}
	if tag.RowsAffected() == 0 {
		return Quota{}, fmt.Errorf("tenant %s has no quota row: %w", tenant, ErrNotFound)
	}
	if err := tx.Emit(ctx, "tenant.expedited", store.Change{Tenant: tenant, Aggregate: "tenant", ID: tenant,
		Data: map[string]string{"until": until.UTC().Format(time.RFC3339)}}); err != nil {
		return Quota{}, err
	}
	return GetQuota(ctx, tx, tenant)
}

// ClearExpedite closes a tenant's expedite lane.
func ClearExpedite(ctx context.Context, tx *store.Tx, tenant string) (Quota, error) {
	if _, err := tx.Exec(ctx, `UPDATE tenant_quotas SET expedited_until = NULL, updated_at = $2 WHERE tenant_id = $1`,
		tenant, clock.Now()); err != nil {
		return Quota{}, err
	}
	if err := tx.Emit(ctx, "tenant.expedited", store.Change{Tenant: tenant, Aggregate: "tenant", ID: tenant,
		Data: map[string]any{"until": nil}}); err != nil {
		return Quota{}, err
	}
	return GetQuota(ctx, tx, tenant)
}
