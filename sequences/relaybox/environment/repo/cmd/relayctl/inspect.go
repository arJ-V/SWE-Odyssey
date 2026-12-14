package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/metadata"

	relayv1 "relaybox.invalid/relay/gen/relay/v1"
	"relaybox.invalid/relay/internal/breaker"
	"relaybox.invalid/relay/internal/console"
	"relaybox.invalid/relay/internal/legacy/retryv0"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/pkg/clock"
	"relaybox.invalid/relay/sdk/go/relaysig"
)

// apiConn dials relay-api (RELAY_API_ADDR) with the operator key (RELAY_OPS_KEY, key-ops).
func apiConn(ctx context.Context) (*grpc.ClientConn, context.Context, error) {
	addr := os.Getenv("RELAY_API_ADDR")
	if addr == "" {
		addr = "127.0.0.1:7400"
	}
	conn, err := grpc.NewClient(addr, grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		return nil, nil, err
	}
	return conn, metadata.AppendToOutgoingContext(ctx, "x-relay-key", os.Getenv("RELAY_OPS_KEY")), nil
}

// parseDuration reads a Go duration, with days allowed in front ("2d", "1d12h").
func parseDuration(s string) (time.Duration, error) {
	days := time.Duration(0)
	if i := strings.Index(s, "d"); i > 0 {
		n, err := strconv.Atoi(s[:i])
		if err != nil {
			return 0, fmt.Errorf("duration %q", s)
		}
		days, s = time.Duration(n)*24*time.Hour, s[i+1:]
		if s == "" {
			return days, nil
		}
	}
	d, err := time.ParseDuration(s)
	return days + d, err
}

func cmdClock(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	_, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	defer pool.Close()
	switch {
	case args[0] == "show" && len(args) == 1:
		t, err := clock.Read(ctx, pool)
		if err != nil {
			return err
		}
		fmt.Printf("platform clock %s (unix %d)\n", t.Format(time.RFC3339), t.Unix())
	case args[0] == "advance" && len(args) == 2:
		d, err := parseDuration(args[1])
		if err != nil {
			return err
		}
		t, err := clock.Advance(ctx, pool, d)
		if err != nil {
			return err
		}
		fmt.Printf("platform clock %s (advanced %s)\n", t.Format(time.RFC3339), d)
	default:
		return errUsage
	}
	return nil
}

func cmdDispatch(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	repo, err := repoRoot("")
	if err != nil {
		return err
	}
	loadEnv(repo)
	switch args[0] {
	case "expedite":
		return cmdExpedite(ctx, args[1:])
	case "pause", "resume":
		conn, cctx, err := apiConn(ctx)
		if err != nil {
			return err
		}
		defer conn.Close()
		admin := relayv1.NewAdminClient(conn)
		var st *relayv1.DispatchStatus
		if args[0] == "pause" {
			st, err = admin.PauseDispatch(cctx, &relayv1.PauseDispatchRequest{Reason: strings.Join(args[1:], " ")})
		} else {
			st, err = admin.ResumeDispatch(cctx, &relayv1.ResumeDispatchRequest{})
		}
		if err != nil {
			return err
		}
		fmt.Printf("dispatching paused: %v\n", st.GetPaused())
		return nil
	case "status":
		pool, err := openDB(ctx)
		if err != nil {
			return err
		}
		defer pool.Close()
		paused, reason, err := store.DispatchPaused(ctx, pool)
		if err != nil {
			return err
		}
		fmt.Printf("paused: %v %s\n", paused, reason)
		mode, err := store.ClaimMode(ctx, pool)
		if err != nil {
			return err
		}
		var note string
		var changed *time.Time
		err = pool.QueryRow(ctx, `SELECT note, changed_at FROM dispatch_settings WHERE name = 'claim_mode'`).
			Scan(&note, &changed)
		switch {
		case errors.Is(err, pgx.ErrNoRows):
			fmt.Printf("claim mode: %s (no setting: the default)\n", mode)
		case err != nil:
			return err
		default:
			when := "-"
			if changed != nil {
				when = changed.UTC().Format(time.RFC3339)
			}
			fmt.Printf("claim mode: %s (set %s: %s)\n", mode, when, note)
		}
		now, err := clock.Read(ctx, pool)
		if err != nil {
			return err
		}
		quotas, err := console.ListQuotas(ctx, pool)
		if err != nil {
			return err
		}
		for _, q := range quotas {
			if q.Expedited(now) {
				fmt.Printf("expedited: %s until %s\n", q.TenantID, fmtTime(q.ExpeditedUntil))
			}
		}
		rows, err := pool.Query(ctx, `SELECT state::text, count(*) FROM deliveries GROUP BY 1 ORDER BY 1`)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var state string
			var n int
			if err := rows.Scan(&state, &n); err != nil {
				return err
			}
			fmt.Printf("  %-10s %d\n", state, n)
		}
		return rows.Err()
	}
	return errUsage
}

// cmdFairness summarizes dispatch_log: what each tenant was handed, against its weight.
func cmdFairness(ctx context.Context, args []string) error {
	fs := flag.NewFlagSet("fairness-report", flag.ContinueOnError)
	since := fs.Int64("since", 0, "only dispatch_log entries after this seq")
	if err := fs.Parse(args); err != nil || fs.NArg() > 0 {
		return errUsage
	}
	_, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	defer pool.Close()
	rows, err := pool.Query(ctx, `SELECT l.tenant_id, count(*), min(l.seq), max(l.seq), q.weight,
			count(*) FILTER (WHERE l.kind = 'first'), count(*) FILTER (WHERE l.kind = 'retry')
		FROM dispatch_log l LEFT JOIN tenant_quotas q ON q.tenant_id = l.tenant_id
		WHERE l.seq > $1 GROUP BY l.tenant_id, q.weight ORDER BY count(*) DESC, l.tenant_id`, *since)
	if err != nil {
		return err
	}
	defer rows.Close()
	type line struct {
		tenant          string
		n, first, last  int64
		weight          *int
		firsts, retries int64
	}
	var lines []line
	total, last := int64(0), *since
	for rows.Next() {
		var l line
		if err := rows.Scan(&l.tenant, &l.n, &l.first, &l.last, &l.weight, &l.firsts, &l.retries); err != nil {
			return err
		}
		lines, total = append(lines, l), total+l.n
		if l.last > last {
			last = l.last
		}
	}
	if err := rows.Err(); err != nil {
		return err
	}
	fmt.Printf("dispatch_log after seq %d: %d dispatch(es); next --since %d\n", *since, total, last)
	fmt.Printf("%-24s %8s %7s %7s %8s %8s %12s\n", "TENANT", "SENT", "SHARE", "WEIGHT", "FIRST", "RETRY", "SEQ RANGE")
	for _, l := range lines {
		weight := "-"
		if l.weight != nil {
			weight = strconv.Itoa(*l.weight)
		}
		fmt.Printf("%-24s %8d %6.1f%% %7s %8d %8d %6d-%d\n", l.tenant, l.n, 100*float64(l.n)/float64(total), weight,
			l.firsts, l.retries, l.first, l.last)
	}
	return nil
}

func cmdDeliveries(ctx context.Context, args []string) error {
	if len(args) == 0 {
		return errUsage
	}
	_, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	defer pool.Close()
	switch args[0] {
	case "show":
		if len(args) != 2 {
			return errUsage
		}
		d, err := store.GetDelivery(ctx, pool, args[1])
		if err != nil {
			return err
		}
		fmt.Printf("delivery %s\n  tenant %s, event %s (%s)\n  subscription %s, endpoint %s\n  state %s, attempt %d, next attempt %s\n  last outcome %s %d\n",
			d.ID, d.TenantID, d.EventID, d.EventType, d.SubscriptionID, d.EndpointID, d.State, d.Attempt,
			d.NextAttemptAt.Format(time.RFC3339), d.LastOutcome, d.LastStatus)
		rows, err := pool.Query(ctx, `SELECT attempt, kind, started_at, outcome, COALESCE(status_code, 0), error, worker
			FROM delivery_attempts WHERE delivery_id = $1 ORDER BY id`, d.ID)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var n, status int
			var kind, outcome, msg, worker string
			var started time.Time
			if err := rows.Scan(&n, &kind, &started, &outcome, &status, &msg, &worker); err != nil {
				return err
			}
			fmt.Printf("  attempt %2d %-8s %s %-16s %3d %s %s\n", n, kind, started.Format(time.RFC3339), outcome, status, worker, msg)
		}
		return rows.Err()
	case "list":
		fs := flag.NewFlagSet("deliveries list", flag.ContinueOnError)
		f := store.DeliveryFilter{}
		fs.StringVar(&f.TenantID, "tenant", "", "")
		fs.StringVar(&f.EndpointID, "endpoint", "", "")
		fs.StringVar(&f.SubscriptionID, "subscription", "", "")
		fs.StringVar(&f.State, "state", "", "pending, scheduled, in_flight, succeeded, dead, held")
		fs.IntVar(&f.Limit, "limit", 50, "")
		if err := fs.Parse(args[1:]); err != nil {
			return errUsage
		}
		ds, err := store.ListDeliveries(ctx, pool, f)
		if err != nil {
			return err
		}
		for _, d := range ds {
			fmt.Printf("%-36s %-12s %-22s %-10s attempt %2d next %s\n", d.ID, d.TenantID, d.EventType, d.State, d.Attempt,
				d.NextAttemptAt.Format(time.RFC3339))
		}
		return nil
	case "requeue-dead":
		fs := flag.NewFlagSet("deliveries requeue-dead", flag.ContinueOnError)
		endpoint := fs.String("endpoint", "", "only this endpoint's dead deliveries")
		tenant := fs.String("tenant", "", "only this tenant's")
		if err := fs.Parse(args[1:]); err != nil {
			return errUsage
		}
		ds, err := store.ListDeliveries(ctx, pool, store.DeliveryFilter{TenantID: *tenant, EndpointID: *endpoint,
			State: "dead", Limit: 500})
		if err != nil {
			return err
		}
		// Spread the requeued deliveries out with the v0 schedule, ten per step.
		now := clock.Now()
		for i, d := range ds {
			next := now.Add(retryv0.Backoff(i/10 + 1))
			if _, err := pool.Exec(ctx, `UPDATE deliveries SET state = 'pending', attempt = 1, next_attempt_at = $2,
				updated_at = $3 WHERE id = $1 AND state = 'dead'`, d.ID, next, now); err != nil {
				return err
			}
		}
		fmt.Printf("requeued %d dead deliveries\n", len(ds))
		return nil
	}
	return errUsage
}

func cmdBreaker(ctx context.Context, args []string) error {
	if len(args) > 0 && args[0] == "policy" {
		return cmdBreakerPolicy(ctx, args[1:])
	}
	if len(args) == 0 || args[0] != "show" || len(args) > 2 {
		return errUsage
	}
	_, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	defer pool.Close()
	var endpoints []string
	if len(args) == 2 {
		endpoints = []string{args[1]}
	} else {
		rows, err := pool.Query(ctx, `SELECT endpoint_id FROM endpoint_breakers WHERE state <> 'closed' ORDER BY endpoint_id`)
		if err != nil {
			return err
		}
		for rows.Next() {
			var id string
			if err := rows.Scan(&id); err != nil {
				rows.Close()
				return err
			}
			endpoints = append(endpoints, id)
		}
		rows.Close()
		if len(endpoints) == 0 {
			fmt.Println("every breaker is closed")
		}
	}
	for _, ep := range endpoints {
		b, err := breaker.Get(ctx, pool, ep)
		if err != nil {
			return fmt.Errorf("%s: %w", ep, err)
		}
		var held int
		_ = pool.QueryRow(ctx, `SELECT count(*) FROM deliveries WHERE endpoint_id = $1 AND state = 'held'`, ep).Scan(&held)
		reopen := "-"
		if b.ReopenAt != nil {
			reopen = b.ReopenAt.UTC().Format(time.RFC3339)
		}
		fmt.Printf("%-28s %-9s failures %d, consecutive opens %d, reopens %s, held %d, probe %s\n", ep, b.State,
			b.Failures, b.ConsecutiveOpens, reopen, held, b.ProbeDeliveryID)
		if p, ok, err := breaker.GetPolicy(ctx, pool, ep); err == nil && ok {
			fmt.Printf("%-28s %s\n", "", policyLine(p, ok))
		}
	}
	return nil
}

func cmdEmit(ctx context.Context, args []string) error {
	fs := flag.NewFlagSet("emit", flag.ContinueOnError)
	tenant := fs.String("tenant", "", "the tenant")
	typ := fs.String("type", "", "the event type")
	data := fs.String("data", "{}", "the event's JSON body")
	count := fs.Int("count", 1, "how many events")
	if err := fs.Parse(args); err != nil || *tenant == "" || *typ == "" || fs.NArg() > 0 {
		return errUsage
	}
	repo, err := repoRoot("")
	if err != nil {
		return err
	}
	loadEnv(repo)
	conn, cctx, err := apiConn(ctx)
	if err != nil {
		return err
	}
	defer conn.Close()
	events := relayv1.NewEventsClient(conn)
	for i := 0; i < *count; i++ {
		rctx := metadata.AppendToOutgoingContext(cctx, "x-relay-request-id", uuid.NewString())
		resp, err := events.Ingest(rctx, &relayv1.IngestRequest{Event: &relayv1.Event{TenantId: *tenant, Type: *typ,
			PayloadJson: *data, Source: "relayctl"}})
		if err != nil {
			return err
		}
		fmt.Println(resp.GetEventId())
	}
	return nil
}

// cmdVerifyTrace checks, with the customer SDK, the signatures of the requests the development
// receiver recorded for a delivery.
func cmdVerifyTrace(ctx context.Context, args []string) error {
	if len(args) != 1 {
		return errUsage
	}
	_, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	defer pool.Close()
	d, err := store.GetDelivery(ctx, pool, args[0])
	if err != nil {
		return err
	}
	ep, err := store.GetEndpoint(ctx, pool, d.EndpointID)
	if err != nil {
		return err
	}
	_, secret, err := store.EndpointSecret(ctx, pool, d.EndpointID)
	if err != nil {
		return err
	}
	key := ep.URL[strings.LastIndex(ep.URL, "/")+1:]
	reqs, err := receiverRequests(ctx, key, 0)
	if err != nil {
		return err
	}
	now, n := clock.Now(), 0
	for _, r := range reqs {
		if r.Delivery != d.ID {
			continue
		}
		n++
		h := http.Header{}
		for name, value := range r.Headers {
			h.Set(name, value)
		}
		verdict := "ok"
		if err := relaysig.Verify(h, []byte(r.Body), []string{secret}, now); err != nil {
			verdict = "FAIL: " + err.Error()
		}
		fmt.Printf("request %d (attempt %d, answered %d): %s\n", r.Seq, r.Attempt, r.Status, verdict)
	}
	if n == 0 {
		return errors.New("the receiver recorded no request for this delivery")
	}
	return nil
}

func cmdAudit(ctx context.Context, args []string) error {
	if len(args) != 1 || args[0] != "outbox" {
		return errUsage
	}
	_, pool, err := repoAndDB(ctx)
	if err != nil {
		return err
	}
	defer pool.Close()
	rows, err := pool.Query(ctx, `SELECT e.id, e.tenant_id, e.type, COALESCE(e.legacy_source, ''), e.ingested_at
		FROM events e
		WHERE NOT EXISTS (SELECT 1 FROM outbox_events o WHERE o.aggregate = 'event' AND o.aggregate_id = e.id)
		ORDER BY e.ingested_at, e.id`)
	if err != nil {
		return err
	}
	defer rows.Close()
	n := 0
	for rows.Next() {
		var id, tenant, typ, legacy string
		var at time.Time
		if err := rows.Scan(&id, &tenant, &typ, &legacy, &at); err != nil {
			return err
		}
		if n < 50 {
			fmt.Printf("%-32s %-12s %-22s %-8s %s\n", id, tenant, typ, legacy, at.Format(time.RFC3339))
		}
		n++
	}
	fmt.Printf("%d event(s) without an outbox row (so without an audit entry)\n", n)
	return rows.Err()
}

// receiverRequest is one request the development receiver recorded.
type receiverRequest struct {
	Seq       int64             `json:"seq"`
	Endpoint  string            `json:"endpoint"`
	EventType string            `json:"event_type"`
	Delivery  string            `json:"delivery"`
	Attempt   int               `json:"attempt"`
	Headers   map[string]string `json:"headers"`
	Body      string            `json:"body"`
	Status    int               `json:"status"`
	Dropped   bool              `json:"dropped"`
	At        string            `json:"received_at"`
}

func receiverControl() string {
	if v := os.Getenv("RELAY_MOCKRX_CONTROL"); v != "" {
		return v
	}
	return "http://127.0.0.1:9091"
}

func receiverRequests(ctx context.Context, endpoint string, since int64) ([]receiverRequest, error) {
	q := url.Values{"since": {strconv.FormatInt(since, 10)}}
	if endpoint != "" {
		q.Set("endpoint", endpoint)
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, receiverControl()+"/requests?"+q.Encode(), nil)
	if err != nil {
		return nil, err
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return nil, fmt.Errorf("the development receiver (relay-mockrx) does not answer: %w", err)
	}
	defer resp.Body.Close()
	var out struct {
		Requests []receiverRequest `json:"requests"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		return nil, err
	}
	return out.Requests, nil
}
