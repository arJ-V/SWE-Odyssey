package portal

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"relaybox.invalid/relay/internal/console"
	"relaybox.invalid/relay/internal/delivery"
	"relaybox.invalid/relay/internal/store"
	"relaybox.invalid/relay/internal/testdb"
	"relaybox.invalid/relay/pkg/sealbox"
)

type receiver struct{ got []delivery.Request }

func (r *receiver) Send(_ context.Context, req delivery.Request) delivery.Result {
	r.got = append(r.got, req)
	return delivery.Result{Status: 204, Header: http.Header{}, Duration: 12 * time.Millisecond}
}

type portalWorld struct {
	t      *testing.T
	srv    *httptest.Server
	pool   *pgxpool.Pool
	rx     *receiver
	secret string // t-acme's portal key
	other  string // t-other's portal key
	ops    string // a platform key
}

func newWorld(t *testing.T) *portalWorld {
	t.Helper()
	pool := testdb.New(t)
	t.Setenv(sealbox.KeyEnv, strings.Repeat("12", 32))
	ctx := context.Background()
	w := &portalWorld{t: t, pool: pool, rx: &receiver{}}
	if err := store.InTx(ctx, pool, func(tx *store.Tx) error {
		if _, err := console.CreatePlan(ctx, tx, console.Plan{Name: "basic", Weight: 1}); err != nil {
			return err
		}
		for _, id := range []string{"t-acme", "t-other"} {
			if _, err := store.CreateTenant(ctx, tx, store.Tenant{ID: id, Name: id, Plan: "basic"}); err != nil {
				return err
			}
		}
		var err error
		if _, w.secret, err = console.CreateKey(ctx, tx, console.KeySpec{TenantID: "t-acme", Scopes: []string{Scope}}); err != nil {
			return err
		}
		if _, w.other, err = console.CreateKey(ctx, tx, console.KeySpec{TenantID: "t-other", Scopes: []string{Scope}}); err != nil {
			return err
		}
		_, w.ops, err = console.CreateKey(ctx, tx, console.KeySpec{Scopes: []string{"tenants:admin", Scope}})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	w.srv = httptest.NewServer((&Server{Pool: pool, Sender: w.rx, Logf: t.Logf}).Handler())
	t.Cleanup(w.srv.Close)
	return w
}

func (w *portalWorld) do(key, method, path string, body any, into any) int {
	w.t.Helper()
	var rd io.Reader
	if body != nil {
		raw, _ := json.Marshal(body)
		rd = bytes.NewReader(raw)
	}
	req, _ := http.NewRequest(method, w.srv.URL+path, rd)
	if key != "" {
		req.Header.Set("Authorization", "Bearer "+key)
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		w.t.Fatal(err)
	}
	defer resp.Body.Close()
	if into != nil {
		if err := json.NewDecoder(resp.Body).Decode(into); err != nil && err != io.EOF {
			w.t.Fatalf("%s %s: %v", method, path, err)
		}
	}
	return resp.StatusCode
}

func TestPortalAuthentication(t *testing.T) {
	w := newWorld(t)
	if code := w.do("", "GET", "/v1/me", nil, nil); code != 401 {
		t.Errorf("no key: %d", code)
	}
	if code := w.do("rk_nope", "GET", "/v1/me", nil, nil); code != 401 {
		t.Errorf("unknown key: %d", code)
	}
	if code := w.do(w.ops, "GET", "/v1/me", nil, nil); code != 403 {
		t.Errorf("a platform key: %d", code)
	}
	var me Me
	if code := w.do(w.secret, "GET", "/v1/me", nil, &me); code != 200 || me.Tenant != "t-acme" || me.Plan != "basic" {
		t.Errorf("me: %d %+v", code, me)
	}
}

func TestPortalEndpointsSubscriptionsAndTests(t *testing.T) {
	w := newWorld(t)
	var created struct {
		Endpoint Endpoint `json:"endpoint"`
		Secret   string   `json:"secret"`
	}
	if code := w.do(w.secret, "POST", "/v1/endpoints", map[string]any{"url": "https://hooks.acme.example/in",
		"description": "orders"}, &created); code != 201 || !strings.HasPrefix(created.Secret, "whsec_") {
		t.Fatalf("create endpoint: %d %+v", code, created)
	}
	id := created.Endpoint.ID
	var got map[string]any
	w.do(w.secret, "GET", "/v1/endpoints/"+id, nil, &got)
	if _, leaked := got["secret"]; leaked {
		t.Fatal("a read returned the secret")
	}
	if code := w.do(w.other, "GET", "/v1/endpoints/"+id, nil, nil); code != 404 {
		t.Fatalf("another tenant's endpoint: %d", code)
	}
	var problem Problem
	if code := w.do(w.secret, "POST", "/v1/endpoints", map[string]any{"url": "https://u:p@x.example"}, &problem); code != 422 ||
		problem.Field != "url" {
		t.Fatalf("credentials in the URL: %d %+v", code, problem)
	}
	var updated Endpoint
	if code := w.do(w.secret, "PATCH", "/v1/endpoints/"+id, map[string]any{"description": "orders v2"}, &updated); code != 200 ||
		updated.Description != "orders v2" || updated.Version != 2 || updated.URL != "https://hooks.acme.example/in" {
		t.Fatalf("patch: %d %+v", code, updated)
	}

	var sub Subscription
	if code := w.do(w.secret, "POST", "/v1/subscriptions", map[string]any{"endpoint_id": id}, &sub); code != 201 {
		t.Fatalf("create subscription: %d", code)
	}
	if code := w.do(w.other, "POST", "/v1/subscriptions", map[string]any{"endpoint_id": id}, &problem); code != 422 {
		t.Fatalf("subscribing another tenant's endpoint: %d", code)
	}
	var kinds int
	if err := w.pool.QueryRow(context.Background(), `SELECT count(*) FROM outbox_events WHERE aggregate_id IN ($1, $2)`,
		id, sub.ID).Scan(&kinds); err != nil || kinds != 3 {
		t.Fatalf("outbox rows for the portal's changes: %d, %v", kinds, err)
	}

	var test TestSend
	if code := w.do(w.secret, "POST", "/v1/endpoints/"+id+"/test", nil, &test); code != 200 || test.Outcome != "ok" ||
		test.StatusCode != 204 {
		t.Fatalf("test send: %d %+v", code, test)
	}
	if len(w.rx.got) != 1 || w.rx.got[0].EventType != TestEventType || w.rx.got[0].Secret != created.Secret ||
		w.rx.got[0].URL != "https://hooks.acme.example/in" {
		t.Fatalf("the test request: %+v", w.rx.got)
	}
	var tests page[TestSend]
	if w.do(w.secret, "GET", "/v1/endpoints/"+id+"/tests", nil, &tests); len(tests.Items) != 1 {
		t.Fatalf("tests list: %+v", tests)
	}
	var logged int
	if err := w.pool.QueryRow(context.Background(), `SELECT count(*) FROM dispatch_log`).Scan(&logged); err != nil || logged != 0 {
		t.Fatalf("a test send reached the dispatch log: %d", logged)
	}

	if code := w.do(w.secret, "DELETE", "/v1/subscriptions/"+sub.ID, nil, nil); code != 204 {
		t.Fatalf("delete: %d", code)
	}
	if code := w.do(w.secret, "GET", "/v1/subscriptions/"+sub.ID, nil, nil); code != 404 {
		t.Fatalf("a deleted subscription: %d", code)
	}
}

func TestPortalMessageLogAndViewer(t *testing.T) {
	w := newWorld(t)
	ctx := context.Background()
	var created struct {
		Endpoint Endpoint `json:"endpoint"`
	}
	w.do(w.secret, "POST", "/v1/endpoints", map[string]any{"url": "https://hooks.acme.example/in"}, &created)
	var sub Subscription
	w.do(w.secret, "POST", "/v1/subscriptions", map[string]any{"endpoint_id": created.Endpoint.ID}, &sub)
	at := testdb.Epoch
	if err := store.InTx(ctx, w.pool, func(tx *store.Tx) error {
		for i, typ := range []string{"order.created", "order.paid", "order.paid"} {
			ev := store.Event{ID: "evt-" + string(rune('a'+i)), TenantID: "t-acme", Type: typ, Payload: []byte(`{"n":1}`),
				OccurredAt: at, IngestedAt: at.Add(time.Duration(i) * time.Second)}
			if err := store.InsertEvent(ctx, tx, ev); err != nil {
				return err
			}
			if _, err := tx.Exec(ctx, `INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt,
					next_attempt_at, created_at, updated_at) VALUES ($1, 't-acme', $2, $3, $4, 'pending', 1, $5, $5, $5)`,
				"dlv-"+ev.ID, ev.ID, sub.ID, created.Endpoint.ID, at); err != nil {
				return err
			}
		}
		_, err := tx.Exec(ctx, `INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code,
				duration_ms, worker) VALUES ('dlv-evt-c', 1, 'first', $1, 'server_error', 503, 40, 'worker-1')`, at)
		return err
	}); err != nil {
		t.Fatal(err)
	}
	var log page[Message]
	if code := w.do(w.secret, "GET", "/v1/messages?type=order.paid&limit=1", nil, &log); code != 200 ||
		len(log.Items) != 1 || log.Items[0].ID != "evt-c" || log.NextCursor == "" {
		t.Fatalf("first page: %d %+v", code, log)
	}
	if len(log.Items[0].Deliveries) != 1 || log.Items[0].Deliveries[0].NextAttemptAt == nil {
		t.Fatalf("deliveries of the message: %+v", log.Items[0].Deliveries)
	}
	var next page[Message]
	w.do(w.secret, "GET", "/v1/messages?type=order.paid&limit=1&cursor="+log.NextCursor, nil, &next)
	if len(next.Items) != 1 || next.Items[0].ID != "evt-b" {
		t.Fatalf("second page: %+v", next)
	}
	var otherLog page[Message]
	if w.do(w.other, "GET", "/v1/messages", nil, &otherLog); len(otherLog.Items) != 0 {
		t.Fatal("another tenant sees t-acme's messages")
	}
	var view DeliveryView
	if code := w.do(w.secret, "GET", "/v1/deliveries/dlv-evt-c", nil, &view); code != 200 || len(view.Attempts) != 1 {
		t.Fatalf("viewer: %d %+v", code, view)
	}
	for _, h := range view.Attempts[0].Request.Headers {
		if h.Name == "X-Relay-Signature" && strings.Contains(h.Value, "v1=") && !strings.Contains(h.Value, "[redacted]") {
			t.Fatalf("signature digest shown: %v", h)
		}
	}
	if code := w.do(w.other, "GET", "/v1/deliveries/dlv-evt-c", nil, nil); code != 404 {
		t.Fatalf("another tenant's delivery: %d", code)
	}
}

func TestPortalCatalogAndEndpointDeliveries(t *testing.T) {
	w := newWorld(t)
	ctx := context.Background()
	var created struct {
		Endpoint Endpoint `json:"endpoint"`
	}
	w.do(w.secret, "POST", "/v1/endpoints", map[string]any{"url": "https://hooks.acme.example/in"}, &created)
	var sub Subscription
	w.do(w.secret, "POST", "/v1/subscriptions", map[string]any{"endpoint_id": created.Endpoint.ID}, &sub)
	if err := store.InTx(ctx, w.pool, func(tx *store.Tx) error {
		for i, typ := range []string{"a.one", "a.two", "a.two", "a.two"} {
			ev := store.Event{ID: "evt-c" + string(rune('a'+i)), TenantID: "t-acme", Type: typ, Payload: []byte(`{}`),
				OccurredAt: testdb.Epoch, IngestedAt: testdb.Epoch.Add(time.Duration(i) * time.Minute)}
			if err := store.InsertEvent(ctx, tx, ev); err != nil {
				return err
			}
			if _, err := tx.Exec(ctx, `INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt,
					next_attempt_at, created_at, updated_at) VALUES ($1, 't-acme', $2, $3, $4, 'pending', 1, $5, $5, $5)`,
				"dlv-"+ev.ID, ev.ID, sub.ID, created.Endpoint.ID, testdb.Epoch); err != nil {
				return err
			}
		}
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	var types page[EventType]
	if code := w.do(w.secret, "GET", "/v1/event-types", nil, &types); code != 200 || len(types.Items) != 2 ||
		types.Items[0].Type != "a.two" || types.Items[0].Events != 3 {
		t.Fatalf("catalogue: %d %+v", code, types)
	}
	var first page[EndpointDelivery]
	if code := w.do(w.secret, "GET", "/v1/endpoints/"+created.Endpoint.ID+"/deliveries?limit=3", nil, &first); code != 200 ||
		len(first.Items) != 3 || first.NextCursor == "" || first.Items[0].ID != "dlv-evt-cd" {
		t.Fatalf("first page: %d %+v", code, first)
	}
	var rest page[EndpointDelivery]
	w.do(w.secret, "GET", "/v1/endpoints/"+created.Endpoint.ID+"/deliveries?limit=3&cursor="+first.NextCursor, nil, &rest)
	if len(rest.Items) != 1 || rest.Items[0].ID != "dlv-evt-ca" || rest.NextCursor != "" {
		t.Fatalf("second page: %+v", rest)
	}
	if code := w.do(w.secret, "GET", "/v1/endpoints/"+created.Endpoint.ID+"/deliveries?state=nope", nil, nil); code != 422 {
		t.Fatalf("an unknown state: %d", code)
	}
	if code := w.do(w.other, "GET", "/v1/endpoints/"+created.Endpoint.ID+"/deliveries", nil, nil); code != 404 {
		t.Fatalf("another tenant's endpoint: %d", code)
	}
}

func TestPortalSubscriptionsPageAndPatch(t *testing.T) {
	w := newWorld(t)
	var created struct {
		Endpoint Endpoint `json:"endpoint"`
	}
	w.do(w.secret, "POST", "/v1/endpoints", map[string]any{"url": "https://hooks.acme.example/a"}, &created)
	var other struct {
		Endpoint Endpoint `json:"endpoint"`
	}
	w.do(w.secret, "POST", "/v1/endpoints", map[string]any{"url": "https://hooks.acme.example/b"}, &other)
	for i := 0; i < 3; i++ {
		w.do(w.secret, "POST", "/v1/subscriptions", map[string]any{"endpoint_id": created.Endpoint.ID}, nil)
	}
	var first page[Subscription]
	if code := w.do(w.secret, "GET", "/v1/subscriptions?limit=2", nil, &first); code != 200 || len(first.Items) != 2 ||
		first.NextCursor == "" {
		t.Fatalf("first page: %d %+v", code, first)
	}
	var second page[Subscription]
	w.do(w.secret, "GET", "/v1/subscriptions?limit=2&cursor="+first.NextCursor, nil, &second)
	if len(second.Items) != 1 {
		t.Fatalf("second page: %+v", second)
	}
	var moved Subscription
	if code := w.do(w.secret, "PATCH", "/v1/subscriptions/"+second.Items[0].ID,
		map[string]any{"endpoint_id": other.Endpoint.ID, "paused": true}, &moved); code != 200 ||
		moved.EndpointID != other.Endpoint.ID || !moved.Paused || moved.Version != 2 {
		t.Fatalf("patch: %d %+v", code, moved)
	}
	var unchanged Subscription
	if code := w.do(w.secret, "PATCH", "/v1/subscriptions/"+moved.ID, map[string]any{}, &unchanged); code != 200 ||
		unchanged.Version != 2 {
		t.Fatalf("an empty patch changes nothing: %d %+v", code, unchanged)
	}
	var p Problem
	if code := w.do(w.secret, "PATCH", "/v1/subscriptions/"+moved.ID, map[string]any{"secret": "x"}, &p); code != 400 {
		t.Fatalf("an unknown field: %d %+v", code, p)
	}
	var filtered page[Subscription]
	w.do(w.secret, "GET", "/v1/subscriptions?endpoint_id="+other.Endpoint.ID, nil, &filtered)
	if len(filtered.Items) != 1 || filtered.Items[0].ID != moved.ID {
		t.Fatalf("by endpoint: %+v", filtered)
	}
}

func TestPortalEndpointHealth(t *testing.T) {
	w := newWorld(t)
	ctx := context.Background()
	var created struct {
		Endpoint Endpoint `json:"endpoint"`
	}
	w.do(w.secret, "POST", "/v1/endpoints", map[string]any{"url": "https://hooks.acme.example/h"}, &created)
	var sub Subscription
	w.do(w.secret, "POST", "/v1/subscriptions", map[string]any{"endpoint_id": created.Endpoint.ID}, &sub)
	if err := store.InTx(ctx, w.pool, func(tx *store.Tx) error {
		if err := store.InsertEvent(ctx, tx, store.Event{ID: "evt-h", TenantID: "t-acme", Type: "a.b", Payload: []byte(`{}`),
			OccurredAt: testdb.Epoch, IngestedAt: testdb.Epoch}); err != nil {
			return err
		}
		if _, err := tx.Exec(ctx, `INSERT INTO deliveries (id, tenant_id, event_id, subscription_id, endpoint_id, state, attempt,
				next_attempt_at, created_at, updated_at) VALUES ('dlv-h', 't-acme', 'evt-h', $1, $2, 'pending', 1, $3, $3, $3)`,
			sub.ID, created.Endpoint.ID, testdb.Epoch); err != nil {
			return err
		}
		for i, a := range []struct {
			outcome string
			status  int
			ms      int
		}{{"server_error", 503, 900}, {"ok", 200, 40}, {"ok", 200, 60}, {"ok", 204, 50}} {
			if _, err := tx.Exec(ctx, `INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code,
					duration_ms, worker) VALUES ('dlv-h', $1, 'first', $2, $3, $4, $5, 'worker-1')`,
				i+1, testdb.Epoch.Add(-time.Duration(4-i)*time.Hour), a.outcome, a.status, a.ms); err != nil {
				return err
			}
		}
		// Older than a day: not counted.
		_, err := tx.Exec(ctx, `INSERT INTO delivery_attempts (delivery_id, attempt, kind, started_at, outcome, status_code,
				duration_ms, worker) VALUES ('dlv-h', 9, 'first', $1, 'timeout', 0, 2000, 'worker-1')`, testdb.Epoch.Add(-30*time.Hour))
		return err
	}); err != nil {
		t.Fatal(err)
	}
	var h Health
	if code := w.do(w.secret, "GET", "/v1/endpoints/"+created.Endpoint.ID+"/health", nil, &h); code != 200 {
		t.Fatalf("health: %d", code)
	}
	if h.Attempts != 4 || h.Accepted != 3 || h.SuccessRate != 0.75 || h.ByOutcome["server_error"] != 1 || h.P50MS != 50 {
		t.Fatalf("health %+v", h)
	}
	if h.LastFailure == nil || h.LastFailure.StatusCode != 503 || h.LastFailure.DeliveryID != "dlv-h" {
		t.Fatalf("last failure %+v", h.LastFailure)
	}
}
