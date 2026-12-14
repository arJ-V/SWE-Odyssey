package console

import (
	"context"
	"fmt"
	"time"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// Quota is a tenant's share of dispatching (ADR 0002) and its expedite lane (ADR 0014). A tenant
// without a tenant_quotas row has HasQuota false.
type Quota struct {
	TenantID       string
	Plan           string
	HasQuota       bool
	Weight         int
	MaxInFlight    int
	ExpeditedUntil *time.Time
	Note           string // why the weight is what it is, when an operator set it
	UpdatedAt      *time.Time
}

// Expedited reports whether the tenant's expedite lane is open at now (platform time).
func (q Quota) Expedited(now time.Time) bool {
	return q.ExpeditedUntil != nil && q.ExpeditedUntil.After(now)
}

const quotaColumns = `t.id, t.plan, q.tenant_id IS NOT NULL, COALESCE(q.weight, 0), COALESCE(q.max_in_flight, 0),
	q.expedited_until, COALESCE(q.note, ''), q.updated_at`

func scanQuota(row interface{ Scan(...any) error }) (Quota, error) {
	var q Quota
	err := row.Scan(&q.TenantID, &q.Plan, &q.HasQuota, &q.Weight, &q.MaxInFlight, &q.ExpeditedUntil, &q.Note, &q.UpdatedAt)
	return q, err
}

// ListQuotas lists every tenant with its plan and quota, by tenant id.
func ListQuotas(ctx context.Context, q store.Querier) ([]Quota, error) {
	rows, err := q.Query(ctx, `SELECT `+quotaColumns+` FROM tenants t
		LEFT JOIN tenant_quotas q ON q.tenant_id = t.id ORDER BY t.id`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Quota
	for rows.Next() {
		qu, err := scanQuota(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, qu)
	}
	return out, rows.Err()
}

// GetQuota reads one tenant's quota.
func GetQuota(ctx context.Context, q store.Querier, tenant string) (Quota, error) {
	qu, err := scanQuota(q.QueryRow(ctx, `SELECT `+quotaColumns+` FROM tenants t
		LEFT JOIN tenant_quotas q ON q.tenant_id = t.id WHERE t.id = $1`, tenant))
	return qu, notFound(err)
}

// SetQuota gives a tenant its weight and in-flight ceiling, keeping its expedite lane.
func SetQuota(ctx context.Context, tx *store.Tx, tenant string, weight, maxInFlight int) (Quota, error) {
	return SetQuotaNoted(ctx, tx, tenant, weight, maxInFlight, "")
}

// SetQuotaNoted is SetQuota with the reason for the weight (shown by `relayctl quotas list` and
// recorded in the change's audit entry, `relayctl quotas history`).
func SetQuotaNoted(ctx context.Context, tx *store.Tx, tenant string, weight, maxInFlight int, note string) (Quota, error) {
	if weight <= 0 || maxInFlight <= 0 {
		return Quota{}, fmt.Errorf("tenant %s: weight and max in flight are positive numbers", tenant)
	}
	if _, err := tx.Exec(ctx, `INSERT INTO tenant_quotas (tenant_id, weight, max_in_flight, note, updated_at)
		VALUES ($1, $2, $3, $4, $5)
		ON CONFLICT (tenant_id) DO UPDATE SET weight = EXCLUDED.weight, max_in_flight = EXCLUDED.max_in_flight,
			note = EXCLUDED.note, updated_at = EXCLUDED.updated_at`, tenant, weight, maxInFlight, note, clock.Now()); err != nil {
		return Quota{}, err
	}
	if err := tx.Emit(ctx, "tenant.updated", store.Change{Tenant: tenant, Aggregate: "tenant", ID: tenant,
		Data: map[string]any{"weight": weight, "max_in_flight": maxInFlight, "note": note}}); err != nil {
		return Quota{}, err
	}
	return GetQuota(ctx, tx, tenant)
}
