package console

import (
	"context"
	"fmt"
	"sort"
	"time"

	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
)

// SetBreakerPolicy gives an endpoint its breaker policy (ADR 0015): until `until`, the outcome
// classes in tripOn are the ones that count against it. The endpoint's tenant is recorded with
// the change.
func SetBreakerPolicy(ctx context.Context, tx *store.Tx, p breaker.Policy) (breaker.Policy, error) {
	if len(p.TripOn) == 0 {
		return breaker.Policy{}, fmt.Errorf("endpoint %s: a policy names at least one outcome class", p.EndpointID)
	}
	for _, c := range p.TripOn {
		if !delivery.KnownClass(c) {
			return breaker.Policy{}, fmt.Errorf("endpoint %s: %q is not an outcome class", p.EndpointID, c)
		}
	}
	if p.Until.IsZero() {
		return breaker.Policy{}, fmt.Errorf("endpoint %s: a policy has an end (until)", p.EndpointID)
	}
	var tenant string
	if err := tx.QueryRow(ctx, `SELECT tenant_id FROM endpoints WHERE id = $1`, p.EndpointID).Scan(&tenant); err != nil {
		return breaker.Policy{}, notFound(err)
	}
	trip := append([]string(nil), p.TripOn...)
	sort.Strings(trip)
	p.TripOn, p.SetAt = trip, clock.Now()
	if _, err := tx.Exec(ctx, `INSERT INTO breaker_policies (endpoint_id, trip_on, until, note, set_by, set_at)
		VALUES ($1, $2, $3, $4, $5, $6)
		ON CONFLICT (endpoint_id) DO UPDATE SET trip_on = EXCLUDED.trip_on, until = EXCLUDED.until,
			note = EXCLUDED.note, set_by = EXCLUDED.set_by, set_at = EXCLUDED.set_at`,
		p.EndpointID, p.TripOn, p.Until, p.Note, p.SetBy, p.SetAt); err != nil {
		return breaker.Policy{}, err
	}
	return p, tx.Emit(ctx, "endpoint.breaker_policy_changed", store.Change{Tenant: tenant, Aggregate: "endpoint",
		ID: p.EndpointID, Data: map[string]any{"trip_on": p.TripOn, "until": p.Until.UTC().Format(time.RFC3339),
			"note": p.Note, "set_by": p.SetBy}})
}

// ClearBreakerPolicy removes an endpoint's breaker policy: the machine's trip_on holds again.
func ClearBreakerPolicy(ctx context.Context, tx *store.Tx, endpoint string) error {
	var tenant string
	if err := tx.QueryRow(ctx, `SELECT tenant_id FROM endpoints WHERE id = $1`, endpoint).Scan(&tenant); err != nil {
		return notFound(err)
	}
	if _, err := tx.Exec(ctx, `DELETE FROM breaker_policies WHERE endpoint_id = $1`, endpoint); err != nil {
		return err
	}
	return tx.Emit(ctx, "endpoint.breaker_policy_changed", store.Change{Tenant: tenant, Aggregate: "endpoint",
		ID: endpoint, Data: map[string]any{"trip_on": nil}})
}
