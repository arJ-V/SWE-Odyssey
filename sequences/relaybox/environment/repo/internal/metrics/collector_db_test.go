package metrics

import (
	"context"
	"testing"

	"relaybox.invalid/relay/internal/testdb"
)

func TestCollectReadsTheDatabase(t *testing.T) {
	pool := testdb.New(t)
	ctx := context.Background()
	if _, err := pool.Exec(ctx, `INSERT INTO dispatch_log (tenant_id, delivery_id, kind, instance, dispatched_at) VALUES
		('t-a', 'd1', 'first', 'dispatcher-1', $1), ('t-a', 'd2', 'retry', 'dispatcher-1', $1),
		('t-a', 'd3', 'first', 'dispatcher-1', $1), ('t-b', 'd4', 'first', 'dispatcher-2', $1)`, testdb.Epoch); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `UPDATE singletons SET holder = 'meter-1' WHERE name = 'meter'`); err != nil {
		t.Fatal(err)
	}
	c := &Collector{Pool: pool, Window: 100}
	snap, err := c.Collect(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if len(c.Last().Gauges) != len(snap.Gauges) {
		t.Fatal("Last is the latest collection")
	}
	values := map[string]float64{}
	for _, s := range snap.Gauges {
		key := s.Name
		for _, l := range []string{"tenant", "name", "holder"} {
			if v, ok := s.Labels[l]; ok {
				key += "/" + v
			}
		}
		values[key] = s.Value
	}
	if values["relay_dispatch_share/t-a"] != 0.75 || values["relay_dispatch_share/t-b"] != 0.25 {
		t.Fatalf("shares: %v", values)
	}
	if values["relay_singleton_held/meter/meter-1"] != 1 || values["relay_singleton_held/audit_export/"] != 0 {
		t.Fatalf("leases: %v", values)
	}
	shares, err := TenantShares(ctx, pool, 2)
	if err != nil || len(shares) != 2 || shares[0].Dispatches != 1 {
		t.Fatalf("over the latest 2: %+v, %v", shares, err)
	}
}
