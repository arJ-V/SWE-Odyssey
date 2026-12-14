// Package metrics collects relaybox's database-side metrics (ADR 0018): what no single process
// knows, read from the database every few seconds by relay-exporter and served as Prometheus text
// (pkg/metrics). Each process also serves its own counters (claims, sends, exports) on its
// RELAY_METRICS_ADDR; deploy/alerts.yaml alerts on both.
package metrics

import (
	"context"
	"fmt"
	"io"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/pkg/clock"
)

// Snapshot is one collection: every gauge, with labels.
type Snapshot struct {
	At     time.Time
	Gauges []Sample
}

// Sample is one labelled value.
type Sample struct {
	Name   string
	Help   string
	Labels map[string]string
	Value  float64
}

// Collector reads the database's metrics.
type Collector struct {
	Pool *pgxpool.Pool
	// Window is how many of the latest dispatch_log rows the per-tenant shares are computed over.
	Window int

	mu   sync.Mutex
	last Snapshot
}

func (c *Collector) window() int {
	if c.Window <= 0 {
		return 5000
	}
	return c.Window
}

// query is one collected metric: a query returning label values then one number.
type query struct {
	name, help string
	labels     []string
	sql        string
}

var queries = []query{
	{"relay_deliveries", "Deliveries by state.", []string{"state"},
		`SELECT state::text, count(*) FROM deliveries GROUP BY state`},
	{"relay_deliveries_in_flight_by_owner", "Deliveries in flight, by the dispatcher process that leased them.", []string{"owner"},
		`SELECT COALESCE(lease_owner, ''), count(*) FROM deliveries WHERE lease_owner IS NOT NULL GROUP BY lease_owner`},
	{"relay_breakers", "Endpoint breakers by state.", []string{"state"},
		`SELECT state, count(*) FROM endpoint_breakers GROUP BY state`},
	{"relay_outbox_unrelayed", "Outbox rows the change relay has not copied to the audit trail yet.", nil,
		`SELECT count(*) FROM outbox_events WHERE relayed_at IS NULL`},
	{"relay_singleton_held", "1 while a singleton's lease is held (by holder), 0 when free.", []string{"name", "holder"},
		`SELECT name, COALESCE(holder, ''), CASE WHEN holder IS NOT NULL THEN 1 ELSE 0 END FROM singletons`},
	{"relay_dispatch_paused", "1 while dispatching is paused.", nil,
		`SELECT CASE WHEN paused THEN 1 ELSE 0 END FROM dispatch_control`},
	{"relay_replay_jobs_open", "Replay jobs pending or running.", nil,
		`SELECT count(*) FROM replay_jobs WHERE status IN ('pending', 'running')`},
	{"relay_audit_sinks_failing", "Audit sinks whose last batch was not acknowledged.", nil,
		`SELECT count(*) FROM audit_sink_state s JOIN audit_sinks k ON k.id = s.sink_id WHERE k.deleted_at IS NULL AND s.failures > 0`},
	{"relay_usage_exports_pending", "Closed usage days finance has not acknowledged.", nil,
		`SELECT count(*) FROM usage_exports WHERE status = 'pending'`},
}

// Collect reads every metric now.
func (c *Collector) Collect(ctx context.Context) (Snapshot, error) {
	snap := Snapshot{At: clock.Real()}
	for _, q := range queries {
		rows, err := c.Pool.Query(ctx, q.sql)
		if err != nil {
			return Snapshot{}, fmt.Errorf("%s: %w", q.name, err)
		}
		for rows.Next() {
			vals := make([]any, len(q.labels)+1)
			labels := make([]string, len(q.labels))
			for i := range q.labels {
				vals[i] = &labels[i]
			}
			var n int64
			vals[len(q.labels)] = &n
			if err := rows.Scan(vals...); err != nil {
				rows.Close()
				return Snapshot{}, fmt.Errorf("%s: %w", q.name, err)
			}
			s := Sample{Name: q.name, Help: q.help, Value: float64(n), Labels: map[string]string{}}
			for i, l := range q.labels {
				s.Labels[l] = labels[i]
			}
			snap.Gauges = append(snap.Gauges, s)
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return Snapshot{}, fmt.Errorf("%s: %w", q.name, err)
		}
	}
	shares, err := TenantShares(ctx, c.Pool, c.window())
	if err != nil {
		return Snapshot{}, err
	}
	for _, s := range shares {
		snap.Gauges = append(snap.Gauges, Sample{Name: "relay_dispatch_share",
			Help:   "Each tenant's share of the latest dispatches (relayctl top).",
			Labels: map[string]string{"tenant": s.Tenant}, Value: s.Share})
	}
	c.mu.Lock()
	c.last = snap
	c.mu.Unlock()
	return snap, nil
}

// Last is the latest snapshot.
func (c *Collector) Last() Snapshot {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.last
}

// Share is one tenant's part of the latest dispatches.
type Share struct {
	Tenant     string
	Dispatches int64
	Share      float64
	ByKind     map[string]int64
}

// TenantShares computes each tenant's share of the latest n dispatch_log rows, largest first.
func TenantShares(ctx context.Context, pool *pgxpool.Pool, n int) ([]Share, error) {
	rows, err := pool.Query(ctx, `SELECT tenant_id, kind, count(*) FROM
			(SELECT tenant_id, kind FROM dispatch_log ORDER BY seq DESC LIMIT $1) recent
		GROUP BY tenant_id, kind`, n)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	byTenant := map[string]*Share{}
	var total int64
	for rows.Next() {
		var tenant, kind string
		var count int64
		if err := rows.Scan(&tenant, &kind, &count); err != nil {
			return nil, err
		}
		s := byTenant[tenant]
		if s == nil {
			s = &Share{Tenant: tenant, ByKind: map[string]int64{}}
			byTenant[tenant] = s
		}
		s.Dispatches += count
		s.ByKind[kind] += count
		total += count
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	out := make([]Share, 0, len(byTenant))
	for _, s := range byTenant {
		if total > 0 {
			s.Share = float64(s.Dispatches) / float64(total)
		}
		out = append(out, *s)
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Dispatches != out[j].Dispatches {
			return out[i].Dispatches > out[j].Dispatches
		}
		return out[i].Tenant < out[j].Tenant
	})
	return out, nil
}

// WriteText writes a snapshot in the Prometheus text format, grouped by metric name.
func WriteText(w io.Writer, snap Snapshot) {
	byName := map[string][]Sample{}
	var names []string
	for _, s := range snap.Gauges {
		if _, ok := byName[s.Name]; !ok {
			names = append(names, s.Name)
		}
		byName[s.Name] = append(byName[s.Name], s)
	}
	sort.Strings(names)
	for _, name := range names {
		samples := byName[name]
		fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s gauge\n", name, samples[0].Help, name)
		for _, s := range samples {
			fmt.Fprintf(w, "%s%s %g\n", name, labelText(s.Labels), s.Value)
		}
	}
}

func labelText(labels map[string]string) string {
	if len(labels) == 0 {
		return ""
	}
	keys := make([]string, 0, len(labels))
	for k := range labels {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	parts := make([]string, len(keys))
	for i, k := range keys {
		v := strings.NewReplacer(`\`, `\\`, `"`, `\"`, "\n", `\n`).Replace(labels[k])
		parts[i] = fmt.Sprintf(`%s="%s"`, k, v)
	}
	return "{" + strings.Join(parts, ",") + "}"
}
