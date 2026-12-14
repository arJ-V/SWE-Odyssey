//go:build integration

package api_test

// The read API over a real Postgres (go test -tags integration, libpq's environment pointing at a
// database the test may create a schema in): each resource of docs/api.md that exists at the
// base, its JSON and its errors. Rows are written through the sinks' own store functions where
// they have one.

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"math/rand"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/internal/api"
	"streamyard/internal/deploy"
	"streamyard/internal/orders"
	"streamyard/internal/refunds"
	"streamyard/pkg/stores"
)

const repoRoot = "../.."

func newTestDB(t *testing.T) *pgxpool.Pool {
	t.Helper()
	if os.Getenv("PGHOST") == "" && os.Getenv("PGDATABASE") == "" {
		t.Skip("no Postgres: set PGHOST/PGDATABASE (libpq environment) to run the integration tests")
	}
	ctx := context.Background()
	schema := fmt.Sprintf("sy_api_test_%d_%d", os.Getpid(), rand.Intn(1_000_000))
	admin, err := pgxpool.New(ctx, "")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := admin.Exec(ctx, "CREATE SCHEMA "+schema); err != nil {
		admin.Close()
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = admin.Exec(context.Background(), "DROP SCHEMA "+schema+" CASCADE")
		admin.Close()
	})
	cfg, err := pgxpool.ParseConfig("")
	if err != nil {
		t.Fatal(err)
	}
	cfg.ConnConfig.RuntimeParams["search_path"] = schema
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	ms, err := deploy.LoadMigrations(repoRoot)
	if err != nil {
		t.Fatal(err)
	}
	for _, m := range ms {
		if _, err := pool.Exec(ctx, m.SQL); err != nil {
			t.Fatalf("migration %s: %v", m.Name, err)
		}
	}
	seed, err := os.ReadFile(filepath.Join(repoRoot, "db", "seed", "reference.sql"))
	if err != nil {
		t.Fatal(err)
	}
	for _, sql := range []string{string(seed), `
INSERT INTO stores (id, name, city, country, timezone, currency, opened_on) VALUES
    ('207', 'Test 207', 'Berlin', 'DE', 'Europe/Berlin', 'EUR', '2024-03-01'),
    ('212', 'Test 212', 'London', 'GB', 'Europe/London', 'GBP', '2024-05-01');
INSERT INTO warehouses (id, name, city, country, timezone, stock_code) VALUES
    ('WT1', 'Test North', 'Leeds', 'GB', 'Europe/London', 'T01'),
    ('WT2', 'Test East', 'Leipzig', 'DE', 'Europe/Berlin', 'T02');`} {
		if _, err := pool.Exec(ctx, sql); err != nil {
			t.Fatal(err)
		}
	}
	return pool
}

type apiTest struct {
	t    *testing.T
	pool *pgxpool.Pool
	srv  *api.Server
}

func newAPITest(t *testing.T) *apiTest {
	pool := newTestDB(t)
	a := &apiTest{t: t, pool: pool}
	a.fill()
	dir, err := stores.Load(context.Background(), pool)
	if err != nil {
		t.Fatal(err)
	}
	a.srv = api.New(pool, dir, slog.New(slog.NewTextHandler(io.Discard, nil)))
	return a
}

var noon = time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)

func (a *apiTest) exec(sql string, args ...any) {
	a.t.Helper()
	if _, err := a.pool.Exec(context.Background(), sql, args...); err != nil {
		a.t.Fatal(err)
	}
}

// fill writes the world every test reads.
func (a *apiTest) fill() {
	ctx := context.Background()
	for i, o := range []struct {
		id, store string
		at        time.Time
		gross     int64
	}{
		{"O-40601", "207", noon, 2847},
		{"O-40602", "207", noon.Add(-2 * time.Hour), 1200},
		{"O-40603", "207", noon.Add(-30 * time.Hour), 500},
		{"O-40604", "212", noon.Add(-time.Hour), 999},
	} {
		cur := "EUR"
		if o.store == "212" {
			cur = "GBP"
		}
		lines := []orders.Line{{LineNo: 1, SKU: "SKU-61001", Qty: 1, UnitPriceMinor: o.gross, LineTotalMinor: o.gross}}
		if i == 0 {
			lines = []orders.Line{{LineNo: 1, SKU: "SKU-61001", Qty: 2, UnitPriceMinor: 999, LineTotalMinor: 1998},
				{LineNo: 2, SKU: "SKU-61002", Qty: 1, UnitPriceMinor: 849, LineTotalMinor: 849}}
		}
		r := orders.Row{OrderID: o.id, StoreID: o.store, PlacedAt: o.at, Currency: cur, GrossMinor: o.gross,
			Fulfilment: "HOME_DELIVERY", DeliverySpeed: "STANDARD", Status: "placed", Source: orders.SourceAvro, Lines: lines}
		if err := orders.Upsert(ctx, a.pool, r); err != nil {
			a.t.Fatal(err)
		}
	}
	note := "carrier confirmed"
	for _, r := range []refunds.Row{
		{RefundID: "R-40601", OrderID: "O-40601", AmountMinor: 849, Currency: "EUR", ReasonCode: "DAMAGED", CreatedAt: noon.Add(time.Hour), Note: &note},
		{RefundID: "R-40602", OrderID: "O-40601", AmountMinor: 999, Currency: "EUR", ReasonCode: "MISSING_ITEM", CreatedAt: noon.Add(2 * time.Hour)},
	} {
		if err := refunds.Insert(ctx, a.pool, r); err != nil {
			a.t.Fatal(err)
		}
	}
	a.exec(`INSERT INTO payments (payment_id, order_id, amount_minor, currency, method, status, occurred_at) VALUES
    ('P-40601', 'O-40601', 2847, 'EUR', 'CARD', 'CAPTURED', $1)`, noon.Add(time.Minute))
	a.exec(`INSERT INTO store_daily_totals (store_id, day, orders, gross_minor, currency) VALUES
    ('207', '2026-06-08', 1, 500, 'EUR'), ('207', '2026-06-09', 2, 4047, NULL), ('212', '2026-06-09', 1, 999, 'GBP')`)
	a.exec(`INSERT INTO dead_letters (dlq_topic, dlq_partition, dlq_offset, origin_topic, origin_partition, origin_offset, reason, error, consumer, dead_at, envelope) VALUES
    ('dlq.orders-sink', 0, 0, 'orders.v2', 3, 1001, 'invalid', 'invalid order: no lines', 'sy-orders', $1, 2),
    ('dlq.orders-sink', 0, 1, 'orders.v2', 4, 2002, 'undecodable', 'decode: body: short buffer', 'sy-orders', $2, 2),
    ('dlq.payments-sink', 0, 0, 'payments.v1', 1, 77, 'invalid', 'payment P-40699: amount 0', 'sy-payments', $3, 1)`,
		noon, noon.Add(time.Minute), noon.Add(-48*time.Hour))
	a.exec(`INSERT INTO finance_export_runs (day, run_at, file_path, file_sha256, order_count, refund_count, orders_gross, refunds_total, daily_gross) VALUES
    ('2026-06-08', $1, '2026-06-08/run-1.csv', 'aa', 1, 0, '{"EUR": 500}', '{}', '{"EUR": 500}'),
    ('2026-06-09', $2, '2026-06-09/run-2.csv', 'bb', 3, 2, '{"EUR": 4047, "GBP": 999}', '{"EUR": 1848}', '{"EUR": 4047, "GBP": 999}'),
    ('2026-06-09', $3, '2026-06-09/run-3.csv', 'cc', 3, 2, '{"EUR": 4047, "GBP": 999}', '{"EUR": 1848}', '{"EUR": 4047, "GBP": 999}')`,
		noon.Add(20*time.Hour), noon.Add(44*time.Hour), noon.Add(45*time.Hour))
}

func (a *apiTest) get(path string, wantStatus int) map[string]any {
	a.t.Helper()
	rec := httptest.NewRecorder()
	a.srv.ServeHTTP(rec, httptest.NewRequest("GET", path, nil))
	if rec.Code != wantStatus {
		a.t.Fatalf("GET %s: %d, want %d: %s", path, rec.Code, wantStatus, rec.Body.String())
	}
	if ct := rec.Header().Get("Content-Type"); ct != "application/json" {
		a.t.Fatalf("GET %s: Content-Type %q", path, ct)
	}
	var body map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
		a.t.Fatalf("GET %s: %v: %s", path, err, rec.Body.String())
	}
	return body
}

func list(body map[string]any, key string) []map[string]any {
	raw, _ := body[key].([]any)
	out := make([]map[string]any, 0, len(raw))
	for _, x := range raw {
		m, _ := x.(map[string]any)
		out = append(out, m)
	}
	return out
}

func field(rows []map[string]any, key string) string {
	var out []string
	for _, r := range rows {
		out = append(out, fmt.Sprint(r[key]))
	}
	return strings.Join(out, ",")
}

func TestHealth(t *testing.T) {
	a := newAPITest(t)
	if body := a.get("/healthz", 200); body["status"] != "ok" {
		t.Fatalf("%v", body)
	}
}

func TestGetOrder(t *testing.T) {
	a := newAPITest(t)
	o, _ := a.get("/v1/orders/O-40601", 200)["order"].(map[string]any)
	if o["order_id"] != "O-40601" || o["store_id"] != "207" || o["gross_minor"] != float64(2847) || o["currency"] != "EUR" ||
		o["placed_at"] != "2026-06-09T12:00:00Z" || o["status"] != "placed" {
		t.Fatalf("order %v", o)
	}
	if lines := list(o, "lines"); field(lines, "sku") != "SKU-61001,SKU-61002" || field(lines, "line_total_minor") != "1998,849" {
		t.Fatalf("lines %v", o["lines"])
	}
	body := a.get("/v1/orders/O-49999", 404)
	if e, _ := body["error"].(map[string]any); e["code"] != "not_found" || e["message"] != "no order O-49999" {
		t.Fatalf("%v", body)
	}
}

func TestOrderRefundsAndPayments(t *testing.T) {
	a := newAPITest(t)
	body := a.get("/v1/orders/O-40601/refunds", 200)
	rs := list(body, "refunds")
	if body["order_id"] != "O-40601" || body["refunded_minor"] != float64(1848) || field(rs, "refund_id") != "R-40601,R-40602" {
		t.Fatalf("refunds %v", body)
	}
	if rs[0]["note"] != "carrier confirmed" || rs[1]["note"] != nil || rs[0]["reason_code"] != "DAMAGED" {
		t.Fatalf("refund rows %v", rs)
	}
	body = a.get("/v1/orders/O-40604/refunds", 200)
	if body["refunded_minor"] != float64(0) || len(list(body, "refunds")) != 0 {
		t.Fatalf("an order without refunds: %v", body)
	}
	if _, isList := body["refunds"].([]any); !isList {
		t.Fatalf("refunds of an order without any is %v, want []", body["refunds"])
	}
	body = a.get("/v1/orders/O-40601/payments", 200)
	if ps := list(body, "payments"); field(ps, "payment_id") != "P-40601" || ps[0]["status"] != "CAPTURED" || ps[0]["amount_minor"] != float64(2847) {
		t.Fatalf("payments %v", body)
	}
}

func TestStores(t *testing.T) {
	a := newAPITest(t)
	ss := list(a.get("/v1/stores", 200), "stores")
	if field(ss, "id") != "207,212" || ss[1]["timezone"] != "Europe/London" || ss[1]["currency"] != "GBP" {
		t.Fatalf("stores %v", ss)
	}
	st, _ := a.get("/v1/stores/207", 200)["store"].(map[string]any)
	if st["city"] != "Berlin" || st["country"] != "DE" {
		t.Fatalf("store %v", st)
	}
	a.get("/v1/stores/919", 404)
	a.get("/v1/stores/919/orders", 404)
	a.get("/v1/stores/919/days", 404)
}

// A store's orders default to the day before ?to (itself defaulting to the far future), newest
// first, and take ?from, ?to and ?limit.
func TestStoreOrders(t *testing.T) {
	a := newAPITest(t)
	body := a.get("/v1/stores/207/orders?from=2026-06-08&to=2026-06-10", 200)
	if got := field(list(body, "orders"), "order_id"); got != "O-40601,O-40602,O-40603" {
		t.Fatalf("store 207 on the 8th and 9th: %s", got)
	}
	body = a.get("/v1/stores/207/orders?to=2026-06-09T12:00:01Z", 200)
	if got := field(list(body, "orders"), "order_id"); got != "O-40601,O-40602" {
		t.Fatalf("the day before 12:00:01: %s", got)
	}
	body = a.get("/v1/stores/207/orders?from=2026-06-08&to=2026-06-10&limit=1", 200)
	if got := field(list(body, "orders"), "order_id"); got != "O-40601" {
		t.Fatalf("limit 1: %s", got)
	}
	body = a.get("/v1/stores/212/orders?from=2020-01-01&to=2020-01-02", 200)
	if _, isList := body["orders"].([]any); !isList || body["store_id"] != "212" {
		t.Fatalf("no orders: %v, want an empty list", body)
	}
	a.get("/v1/stores/207/orders?from=last-week", 400)
	a.get("/v1/stores/207/orders?limit=0", 400)
}

func TestStoreDays(t *testing.T) {
	a := newAPITest(t)
	days := list(a.get("/v1/stores/207/days", 200), "days")
	if field(days, "day") != "2026-06-08,2026-06-09" || field(days, "gross_minor") != "500,4047" {
		t.Fatalf("days %v", days)
	}
	if days[1]["currency"] != "EUR" {
		t.Errorf("a day without a currency takes the store's: %v", days[1])
	}
	days = list(a.get("/v1/stores/207/days?from=2026-06-09&to=2026-06-09", 200), "days")
	if field(days, "day") != "2026-06-09" || days[0]["orders"] != float64(2) {
		t.Fatalf("one day: %v", days)
	}
	a.get("/v1/stores/207/days?from=2026-06-09T00:00:00Z", 400)
}

func TestSKUOrders(t *testing.T) {
	a := newAPITest(t)
	body := a.get("/v1/skus/SKU-61001/orders", 200)
	ids, _ := body["order_ids"].([]any)
	if len(ids) != 4 || ids[0] != "O-40601" || ids[3] != "O-40603" || body["sku"] != "SKU-61001" {
		t.Fatalf("%v", body)
	}
	body = a.get("/v1/skus/SKU-00000/orders", 200)
	if ids, isList := body["order_ids"].([]any); !isList || len(ids) != 0 {
		t.Fatalf("an unknown SKU: %v", body)
	}
}

func TestWarehouses(t *testing.T) {
	a := newAPITest(t)
	ws := list(a.get("/v1/warehouses", 200), "warehouses")
	if field(ws, "id") != "WT1,WT2" || field(ws, "stock_code") != "T01,T02" || ws[1]["city"] != "Leipzig" {
		t.Fatalf("warehouses %v", ws)
	}
}

func TestDeadLetters(t *testing.T) {
	a := newAPITest(t)
	all := list(a.get("/v1/dead-letters", 200), "dead_letters")
	if field(all, "dlq_offset") != "1,0,0" || field(all, "envelope") != "2,2,1" {
		t.Fatalf("newest first: %v", all)
	}
	if all[0]["origin_topic"] != "orders.v2" || all[0]["origin_offset"] != float64(2002) || all[0]["reason"] != "undecodable" {
		t.Fatalf("letter %v", all[0])
	}
	if got := field(list(a.get("/v1/dead-letters?group=payments-sink", 200), "dead_letters"), "consumer"); got != "sy-payments" {
		t.Fatalf("payments-sink: %s", got)
	}
	if got := field(list(a.get("/v1/dead-letters?reason=invalid", 200), "dead_letters"), "dlq_topic"); got != "dlq.orders-sink,dlq.payments-sink" {
		t.Fatalf("invalid: %s", got)
	}
	if got := list(a.get("/v1/dead-letters?limit=1", 200), "dead_letters"); len(got) != 1 {
		t.Fatalf("limit 1: %v", got)
	}
	a.get("/v1/dead-letters?limit=x", 400)
}

func TestFinanceExports(t *testing.T) {
	a := newAPITest(t)
	runs := list(a.get("/v1/finance/exports", 200), "runs")
	if field(runs, "day") != "2026-06-08,2026-06-09,2026-06-09" {
		t.Fatalf("runs %v", runs)
	}
	last := runs[2]
	og, _ := last["orders_gross"].(map[string]any)
	rt, _ := last["refunds_total"].(map[string]any)
	if og["GBP"] != float64(999) || rt["EUR"] != float64(1848) || last["refund_count"] != float64(2) {
		t.Fatalf("run %v", last)
	}
	runs = list(a.get("/v1/finance/exports?from=2026-06-09&to=2026-06-09", 200), "runs")
	if len(runs) != 2 || runs[0]["run_at"].(string) >= runs[1]["run_at"].(string) {
		t.Fatalf("the 9th's runs, oldest first: %v", runs)
	}
	a.get("/v1/finance/exports?from=June", 400)
}

func TestHealthWithoutTheDatabase(t *testing.T) {
	pool := newTestDB(t)
	dir, err := stores.Load(context.Background(), pool)
	if err != nil {
		t.Fatal(err)
	}
	srv := api.New(pool, dir, slog.New(slog.NewTextHandler(io.Discard, nil)))
	pool.Close()
	rec := httptest.NewRecorder()
	srv.ServeHTTP(rec, httptest.NewRequest("GET", "/healthz", nil))
	if rec.Code != http.StatusServiceUnavailable || !strings.Contains(rec.Body.String(), `"unavailable"`) {
		t.Fatalf("%d %s", rec.Code, rec.Body.String())
	}
}
