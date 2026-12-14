package dispatch

import (
	"context"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"

	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/internal/retry"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// The selection of dispatchable deliveries (ADR 0002). This file is the only place that selects
// them (H5-claim-path): a due delivery is pending (or scheduled, for the sweep) with
// next_attempt_at at or before the platform clock, and held deliveries wait for their breaker.

// batchSize is the size of a batch in batch mode.
const batchSize = 500

// Claim selects deliveries for this dispatcher process.
//
// Two modes; the one in use is the live setting claim_mode of dispatch_settings, which the send
// loop reads before every claim (SetMode):
//
//	fair   per tenant with due work and a tenant_quotas row, a FOR UPDATE SKIP LOCKED claim of up
//	       to quantum × weight deliveries in due order, inside a LATERAL subquery (Postgres allows
//	       no FOR UPDATE at a level with GROUP BY or window functions); deficit round robin across
//	       cycles (fairq.go); expedited tenants first (ADR 0014). Safe in any number of processes.
//	batch  one batch of the 500 deliveries that have been due longest, read without locks and
//	       served until it is empty, then the next batch; expedited tenants are left out of it and
//	       served first, within their bound (ADR 0014). Not safe in several processes.
type Claim struct {
	mode        string
	instance    string
	maxInFlight int
	quantum     int
	fair        *fairQueue
	batch       []string
}

// SetMode switches the claim mode; a batch not yet served is dropped when it changes.
func (c *Claim) SetMode(mode string) error {
	switch mode {
	case "fair", "batch":
	default:
		return fmt.Errorf("dispatch_settings claim_mode %q: fair or batch", mode)
	}
	if mode != c.mode {
		c.mode, c.batch = mode, nil
	}
	return nil
}

// Claimed is a delivery the send loop hands out.
type Claimed struct {
	ID       string
	TenantID string
	Attempt  int
	Versions store.Versions
}

// InFlight counts this process's deliveries in flight.
func (c *Claim) InFlight(ctx context.Context, q store.Querier) (int, error) {
	var n int
	err := q.QueryRow(ctx, `SELECT count(*) FROM deliveries WHERE state = 'in_flight' AND lease_owner = $1`,
		c.instance).Scan(&n)
	return n, err
}

// Next claims the deliveries to dispatch now, in tx, within this process's in-flight capacity.
func (c *Claim) Next(ctx context.Context, tx pgx.Tx, now time.Time) ([]Claimed, error) {
	inFlight, err := c.InFlight(ctx, tx)
	if err != nil {
		return nil, err
	}
	capacity := c.maxInFlight - inFlight
	if capacity <= 0 {
		return nil, nil
	}
	if c.mode == "batch" {
		return c.nextBatch(ctx, tx, now, capacity)
	}
	return c.nextFair(ctx, tx, now, capacity)
}

func (c *Claim) nextFair(ctx context.Context, tx pgx.Tx, now time.Time, capacity int) ([]Claimed, error) {
	rows, err := tx.Query(ctx, `SELECT q.tenant_id, q.weight, COALESCE(q.expedited_until > $1, false) FROM tenant_quotas q
		WHERE EXISTS (SELECT 1 FROM deliveries d
			WHERE d.tenant_id = q.tenant_id AND d.state = 'pending' AND d.next_attempt_at <= $1)
		ORDER BY q.tenant_id`, now)
	if err != nil {
		return nil, err
	}
	var expedited, due []tenantWeight
	for rows.Next() {
		var t tenantWeight
		if err := rows.Scan(&t.Tenant, &t.Weight, &t.Expedited); err != nil {
			rows.Close()
			return nil, err
		}
		if t.Expedited {
			expedited = append(expedited, t)
		} else {
			due = append(due, t)
		}
	}
	rows.Close()
	// Expedited tenants (ADR 0014) are served first and get at most half of the cycle's claims: the
	// others share half of the cycle by weight, and the expedited tenants, split by weight, take at
	// most as many as the others claimed (the whole cycle when no other tenant has due work).
	share := capacity
	if len(expedited) > 0 && len(due) > 0 {
		share = capacity - capacity/2
	}
	var others []Claimed
	if grants := c.fair.Plan(due, share, c.quantum); len(grants) > 0 {
		tenants, limits := make([]string, len(grants)), make([]int32, len(grants))
		for i, g := range grants {
			tenants[i], limits[i] = g.Tenant, int32(g.N)
		}
		got, err := c.claimFor(ctx, tx, now, tenants, limits)
		if err != nil {
			return nil, err
		}
		counts := map[string]int{}
		for _, cl := range got {
			counts[cl.TenantID]++
		}
		for _, g := range grants {
			c.fair.Settle(g.Tenant, counts[g.Tenant])
		}
		others = got
	}
	if len(expedited) == 0 {
		return others, nil
	}
	bound := capacity - len(others)
	if len(due) > 0 && len(others) < bound {
		bound = len(others)
	}
	total := 0
	for _, t := range expedited {
		total += t.Weight
	}
	tenants, limits := make([]string, len(expedited)), make([]int32, len(expedited))
	for i, t := range expedited {
		tenants[i], limits[i] = t.Tenant, int32(bound*t.Weight/total)
	}
	first, err := c.claimFor(ctx, tx, now, tenants, limits)
	if err != nil {
		return nil, err
	}
	return append(first, others...), nil
}

// claimFor claims, for each tenant, up to its limit of due deliveries, in the order they became
// due: FOR UPDATE SKIP LOCKED inside a per-tenant LATERAL subquery (ADR 0002).
func (c *Claim) claimFor(ctx context.Context, tx pgx.Tx, now time.Time, tenants []string, limits []int32) ([]Claimed, error) {
	return scanClaimed(tx.Query(ctx, `SELECT x.id, x.tenant_id, x.attempt, x.config_versions
		FROM unnest($1::text[], $2::int[]) WITH ORDINALITY AS g(tenant_id, n, ord)
		CROSS JOIN LATERAL (
			SELECT d.id, d.tenant_id, COALESCE(d.attempt, 1) AS attempt, d.config_versions, d.next_attempt_at, d.seq
			FROM deliveries d
			WHERE d.tenant_id = g.tenant_id AND d.state = 'pending' AND d.next_attempt_at <= $3
			  AND NOT EXISTS (SELECT 1 FROM endpoint_breakers b
			                  WHERE b.endpoint_id = d.endpoint_id AND b.state <> 'closed')
			ORDER BY d.next_attempt_at, d.seq
			LIMIT g.n
			FOR UPDATE OF d SKIP LOCKED) x
		ORDER BY g.ord, x.next_attempt_at, x.seq`, tenants, limits, now))
}

// nextBatch serves the batch. Tenants with an open expedite lane (ADR 0014) are left out of it: their
// due work is served first, within the same bound as in fair mode (expediteLanes).
func (c *Claim) nextBatch(ctx context.Context, tx pgx.Tx, now time.Time, capacity int) ([]Claimed, error) {
	expedited, err := c.expeditedDue(ctx, tx, now)
	if err != nil {
		return nil, err
	}
	if len(c.batch) == 0 {
		rows, err := tx.Query(ctx, `SELECT d.id FROM deliveries d
			WHERE d.state = 'pending' AND d.next_attempt_at <= $1
			  AND NOT EXISTS (SELECT 1 FROM tenant_quotas q WHERE q.tenant_id = d.tenant_id AND q.expedited_until > $1)
			ORDER BY d.next_attempt_at, d.seq LIMIT $2`, now, batchSize)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var id string
			if err := rows.Scan(&id); err != nil {
				rows.Close()
				return nil, err
			}
			c.batch = append(c.batch, id)
		}
		rows.Close()
	}
	othersDue := len(c.batch) > 0
	take := capacity
	if len(expedited) > 0 && othersDue {
		take = capacity - capacity/2
	}
	if take > len(c.batch) {
		take = len(c.batch)
	}
	var others []Claimed
	if take > 0 {
		ids := c.batch[:take]
		c.batch = c.batch[take:]
		others, err = scanClaimed(tx.Query(ctx, `SELECT d.id, d.tenant_id, COALESCE(d.attempt, 1), d.config_versions
			FROM unnest($1::text[]) WITH ORDINALITY AS b(id, ord) JOIN deliveries d ON d.id = b.id
			WHERE d.state = 'pending'
			  AND NOT EXISTS (SELECT 1 FROM tenant_quotas q WHERE q.tenant_id = d.tenant_id AND q.expedited_until > $2)
			ORDER BY b.ord`, ids, now))
		if err != nil {
			return nil, err
		}
	}
	if len(expedited) == 0 {
		return others, nil
	}
	first, err := c.expediteLanes(ctx, tx, now, expedited, capacity, others, othersDue)
	if err != nil {
		return nil, err
	}
	return append(first, others...), nil
}

// expeditedDue lists the tenants whose expedite lane is open and that have due work.
func (c *Claim) expeditedDue(ctx context.Context, tx pgx.Tx, now time.Time) ([]tenantWeight, error) {
	rows, err := tx.Query(ctx, `SELECT q.tenant_id, q.weight FROM tenant_quotas q
		WHERE q.expedited_until > $1
		  AND EXISTS (SELECT 1 FROM deliveries d
			WHERE d.tenant_id = q.tenant_id AND d.state = 'pending' AND d.next_attempt_at <= $1)
		ORDER BY q.tenant_id`, now)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []tenantWeight
	for rows.Next() {
		t := tenantWeight{Expedited: true}
		if err := rows.Scan(&t.Tenant, &t.Weight); err != nil {
			return nil, err
		}
		out = append(out, t)
	}
	return out, rows.Err()
}

// expediteLanes claims for the expedited tenants (ADR 0014), split by weight: together at most as
// many as the others claimed this cycle while the others have due work, the rest of the capacity
// when they have none.
func (c *Claim) expediteLanes(ctx context.Context, tx pgx.Tx, now time.Time, expedited []tenantWeight, capacity int,
	others []Claimed, othersDue bool) ([]Claimed, error) {
	bound := capacity - len(others)
	if othersDue && len(others) < bound {
		bound = len(others)
	}
	total := 0
	for _, t := range expedited {
		total += t.Weight
	}
	tenants, limits := make([]string, len(expedited)), make([]int32, len(expedited))
	for i, t := range expedited {
		tenants[i], limits[i] = t.Tenant, int32(bound*t.Weight/total)
	}
	return c.claimFor(ctx, tx, now, tenants, limits)
}

func scanClaimed(rows pgx.Rows, err error) ([]Claimed, error) {
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Claimed
	for rows.Next() {
		var cl Claimed
		if err := rows.Scan(&cl.ID, &cl.TenantID, &cl.Attempt, &cl.Versions); err != nil {
			return nil, err
		}
		out = append(out, cl)
	}
	return out, rows.Err()
}

// HoldBlocked moves the due deliveries of endpoints whose breaker is not closed to held. A held
// scheduled delivery counts its next attempt, so a held delivery's attempt is always the one it
// will make.
func (c *Claim) HoldBlocked(ctx context.Context, q store.Querier, now time.Time) (int64, error) {
	tag, err := q.Exec(ctx, `UPDATE deliveries d
		SET state = 'held', updated_at = $1,
		    attempt = CASE WHEN d.state = 'scheduled' THEN COALESCE(d.attempt, 0) + 1 ELSE d.attempt END
		WHERE d.state IN ('pending', 'scheduled') AND d.next_attempt_at <= $1
		  AND EXISTS (SELECT 1 FROM endpoint_breakers b WHERE b.endpoint_id = d.endpoint_id AND b.state <> 'closed')`,
		now)
	return tag.RowsAffected(), err
}

// DueRetries lists scheduled deliveries whose next attempt is due, longest due first.
func (c *Claim) DueRetries(ctx context.Context, q store.Querier, now time.Time, limit int) ([]retry.Due, error) {
	rows, err := q.Query(ctx, `SELECT d.id, d.tenant_id, d.endpoint_id FROM deliveries d
		WHERE d.state = 'scheduled' AND d.next_attempt_at <= $1
		ORDER BY d.next_attempt_at, d.seq LIMIT $2`, now, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []retry.Due
	for rows.Next() {
		var r retry.Due
		if err := rows.Scan(&r.ID, &r.TenantID, &r.EndpointID); err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, rows.Err()
}

// ExpireLeases makes deliveries whose lease ran out (real time: their dispatcher or worker went
// away) pending again.
func (c *Claim) ExpireLeases(ctx context.Context, q store.Querier, real time.Time) (int64, error) {
	tag, err := q.Exec(ctx, `UPDATE deliveries SET state = 'pending', lease_owner = NULL, lease_until = NULL,
			updated_at = $2
		WHERE state = 'in_flight' AND lease_until < $1`, real, clock.Now())
	return tag.RowsAffected(), err
}

// OldestHeld is the endpoint's held delivery that has waited longest.
func (c *Claim) OldestHeld(ctx context.Context, q breaker.Execer, endpoint string) (string, bool, error) {
	var id string
	err := q.QueryRow(ctx, `SELECT d.id FROM deliveries d WHERE d.endpoint_id = $1 AND d.state = 'held'
		ORDER BY d.next_attempt_at, d.seq LIMIT 1`, endpoint).Scan(&id)
	if err == pgx.ErrNoRows {
		return "", false, nil
	}
	return id, err == nil, err
}

// HeldFor lists the endpoint's held deliveries in due order.
func (c *Claim) HeldFor(ctx context.Context, q breaker.Execer, endpoint string) ([]string, error) {
	rows, err := q.Query(ctx, `SELECT d.id FROM deliveries d WHERE d.endpoint_id = $1 AND d.state = 'held'
		ORDER BY d.next_attempt_at, d.seq`, endpoint)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var ids []string
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}

// ClosedWithHeld lists endpoints whose breaker is closed but which still have held deliveries.
func (c *Claim) ClosedWithHeld(ctx context.Context, q breaker.Execer) ([]string, error) {
	rows, err := q.Query(ctx, `SELECT DISTINCT d.endpoint_id FROM deliveries d
		JOIN endpoint_breakers b ON b.endpoint_id = d.endpoint_id
		WHERE d.state = 'held' AND b.state = 'closed' ORDER BY d.endpoint_id`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var ids []string
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}
