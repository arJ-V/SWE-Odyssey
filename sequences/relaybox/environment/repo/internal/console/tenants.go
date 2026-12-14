package console

import (
	"context"
	"errors"
	"fmt"
	"net/mail"
	"sort"
	"strings"
	"time"

	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// Tenants as the console shows them (ADR 0011): the tenant, its plan, its quota and expedite lane,
// and how much it has configured. Tenants are made by Admin.CreateTenant; the console reads them
// and keeps their contacts.

// TenantDetail is one tenant with what the console knows of it.
type TenantDetail struct {
	ID             string
	Name           string
	Plan           string
	CreatedAt      time.Time
	HasQuota       bool
	Weight         int
	MaxInFlight    int
	ExpeditedUntil *time.Time
	QuotaNote      string
	Keys           int // live keys
	Endpoints      int // endpoints not disabled
	Subscriptions  int // subscriptions not deleted
}

// TenantFilter selects tenants for ListTenants.
type TenantFilter struct {
	Plan  string // only tenants on this plan
	After string // the last tenant id of the previous page
	Limit int    // 1-500, default 50
	// NoQuota keeps only tenants without a tenant_quotas row (a release must give them one).
	NoQuota bool
}

const tenantDetailSelect = `SELECT t.id, t.name, t.plan, t.created_at, q.tenant_id IS NOT NULL,
		COALESCE(q.weight, 0), COALESCE(q.max_in_flight, 0), q.expedited_until, COALESCE(q.note, ''),
		(SELECT count(*) FROM api_keys k WHERE k.tenant_id = t.id AND k.revoked_at IS NULL),
		(SELECT count(*) FROM endpoints e WHERE e.tenant_id = t.id AND NOT e.disabled),
		(SELECT count(*) FROM subscriptions s WHERE s.tenant_id = t.id AND s.deleted_at IS NULL)
	FROM tenants t LEFT JOIN tenant_quotas q ON q.tenant_id = t.id`

func scanTenantDetail(row interface{ Scan(...any) error }) (TenantDetail, error) {
	var t TenantDetail
	err := row.Scan(&t.ID, &t.Name, &t.Plan, &t.CreatedAt, &t.HasQuota, &t.Weight, &t.MaxInFlight,
		&t.ExpeditedUntil, &t.QuotaNote, &t.Keys, &t.Endpoints, &t.Subscriptions)
	return t, err
}

// ListTenants lists tenants by id, a page at a time. The returned token is the last id, or "" on
// the last page.
func ListTenants(ctx context.Context, q store.Querier, f TenantFilter) ([]TenantDetail, string, error) {
	limit := f.Limit
	if limit <= 0 {
		limit = 50
	}
	if limit > 500 {
		limit = 500
	}
	where := []string{"t.id > $1"}
	args := []any{f.After}
	if f.Plan != "" {
		args = append(args, f.Plan)
		where = append(where, fmt.Sprintf("t.plan = $%d", len(args)))
	}
	if f.NoQuota {
		where = append(where, "q.tenant_id IS NULL")
	}
	args = append(args, limit+1)
	rows, err := q.Query(ctx, tenantDetailSelect+` WHERE `+strings.Join(where, " AND ")+
		fmt.Sprintf(` ORDER BY t.id LIMIT $%d`, len(args)), args...)
	if err != nil {
		return nil, "", err
	}
	defer rows.Close()
	var out []TenantDetail
	for rows.Next() {
		t, err := scanTenantDetail(rows)
		if err != nil {
			return nil, "", err
		}
		out = append(out, t)
	}
	if err := rows.Err(); err != nil {
		return nil, "", err
	}
	next := ""
	if len(out) > limit {
		out = out[:limit]
		next = out[limit-1].ID
	}
	return out, next, nil
}

// GetTenantDetail reads one tenant.
func GetTenantDetail(ctx context.Context, q store.Querier, id string) (TenantDetail, error) {
	t, err := scanTenantDetail(q.QueryRow(ctx, tenantDetailSelect+` WHERE t.id = $1`, id))
	return t, notFound(err)
}

// PlanSummary is how many tenants a plan has, and how many of them have a quota row.
type PlanSummary struct {
	Plan       string
	Weight     int
	Tenants    int
	WithQuota  int
	Expedited  int
	ContractWt int // tenants whose quota weight differs from the plan's
}

// SummarizePlans counts tenants per plan, for `relayctl tenants summary`.
func SummarizePlans(ctx context.Context, q store.Querier) ([]PlanSummary, error) {
	now := clock.Now()
	rows, err := q.Query(ctx, `SELECT p.name, p.weight, count(t.id), count(qq.tenant_id),
			count(*) FILTER (WHERE qq.expedited_until > $1),
			count(*) FILTER (WHERE qq.tenant_id IS NOT NULL AND qq.weight <> p.weight)
		FROM plans p
		LEFT JOIN tenants t ON t.plan = p.name
		LEFT JOIN tenant_quotas qq ON qq.tenant_id = t.id
		GROUP BY p.name, p.weight ORDER BY p.name`, now)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []PlanSummary
	for rows.Next() {
		var s PlanSummary
		if err := rows.Scan(&s.Plan, &s.Weight, &s.Tenants, &s.WithQuota, &s.Expedited, &s.ContractWt); err != nil {
			return nil, err
		}
		out = append(out, s)
	}
	return out, rows.Err()
}

// Contacts: whom relaybox's operators reach at a tenant, per kind. The portal shows them to the
// tenant; on-call calls the security contact when the tenant's audit export fails.

// ContactKinds are the kinds of contact a tenant may have.
var ContactKinds = []string{"billing", "security", "technical"}

// Contact is one of a tenant's contacts.
type Contact struct {
	TenantID  string
	Kind      string
	Name      string
	Email     string
	UpdatedAt time.Time
}

func validContactKind(kind string) bool {
	for _, k := range ContactKinds {
		if k == kind {
			return true
		}
	}
	return false
}

// ListContacts lists a tenant's contacts by kind.
func ListContacts(ctx context.Context, q store.Querier, tenant string) ([]Contact, error) {
	rows, err := q.Query(ctx, `SELECT tenant_id, kind, name, email, updated_at FROM tenant_contacts
		WHERE tenant_id = $1 ORDER BY kind`, tenant)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Contact
	for rows.Next() {
		var c Contact
		if err := rows.Scan(&c.TenantID, &c.Kind, &c.Name, &c.Email, &c.UpdatedAt); err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	return out, rows.Err()
}

// SetContact sets (or replaces) a tenant's contact of one kind.
func SetContact(ctx context.Context, tx *store.Tx, c Contact) (Contact, error) {
	if !validContactKind(c.Kind) {
		return Contact{}, fmt.Errorf("contact kind %q: one of %s", c.Kind, strings.Join(ContactKinds, ", "))
	}
	addr, err := mail.ParseAddress(c.Email)
	if err != nil || addr.Address != strings.TrimSpace(c.Email) {
		return Contact{}, fmt.Errorf("contact email %q: a plain address (name@domain)", c.Email)
	}
	if _, err := store.GetTenant(ctx, tx, c.TenantID); err != nil {
		return Contact{}, notFound(err)
	}
	c.UpdatedAt = clock.Now()
	if _, err := tx.Exec(ctx, `INSERT INTO tenant_contacts (tenant_id, kind, name, email, updated_at)
		VALUES ($1, $2, $3, $4, $5)
		ON CONFLICT (tenant_id, kind) DO UPDATE SET name = EXCLUDED.name, email = EXCLUDED.email,
			updated_at = EXCLUDED.updated_at`, c.TenantID, c.Kind, c.Name, c.Email, c.UpdatedAt); err != nil {
		return Contact{}, err
	}
	err = tx.Emit(ctx, "tenant.updated", store.Change{Tenant: c.TenantID, Aggregate: "tenant", ID: c.TenantID,
		Data: map[string]any{"contact": c.Kind, "email": c.Email, "name": c.Name}})
	return c, err
}

// RemoveContact removes a tenant's contact of one kind.
func RemoveContact(ctx context.Context, tx *store.Tx, tenant, kind string) error {
	tag, err := tx.Exec(ctx, `DELETE FROM tenant_contacts WHERE tenant_id = $1 AND kind = $2`, tenant, kind)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return tx.Emit(ctx, "tenant.updated", store.Change{Tenant: tenant, Aggregate: "tenant", ID: tenant,
		Data: map[string]any{"contact": kind, "removed": true}})
}

// Changes: the console's history of an object, from the audit trail (ADR 0001: the change relay
// copies every outbox row there).

// Change is one recorded change of a console object.
type Change struct {
	Seq        int64
	Kind       string
	RecordedAt time.Time
	Data       map[string]any
}

// ErrNoHistory is returned when an object has no recorded change at all.
var ErrNoHistory = errors.New("no recorded change")

// History lists an object's changes, oldest first, for an aggregate the console writes (tenant,
// plan, key, endpoint for its breaker policy).
func History(ctx context.Context, q store.Querier, aggregate, id string) ([]Change, error) {
	switch aggregate {
	case "tenant", "plan", "key", "endpoint":
	default:
		return nil, fmt.Errorf("history of %q: tenant, plan, key or endpoint", aggregate)
	}
	rows, err := q.Query(ctx, `SELECT seq, kind, recorded_at, COALESCE(payload->'data', '{}'::jsonb) FROM audit_log
		WHERE aggregate = $1 AND aggregate_id = $2 ORDER BY seq`, aggregate, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Change
	for rows.Next() {
		var c Change
		if err := rows.Scan(&c.Seq, &c.Kind, &c.RecordedAt, &c.Data); err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if len(out) == 0 {
		return nil, ErrNoHistory
	}
	return out, nil
}

// ChangedKeys lists the data fields a change set, sorted, for a one-line summary.
func (c Change) ChangedKeys() []string {
	keys := make([]string, 0, len(c.Data))
	for k := range c.Data {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}
