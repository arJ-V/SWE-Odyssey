//go:build integration

package api_test

// The newer resources (routes_extra.go) over the same world as api_integration_test.go: order
// search, refunds and payments on their own, a day across stores, dead letters one
// at a time and counted, finance runs with their files, readiness, and conditional GET.

import (
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"streamyard/internal/api"
	"streamyard/internal/finance"
	"streamyard/pkg/eventtime"
	"streamyard/pkg/stores"
)

// dir loads the directory as it is now.
func (a *apiTest) dir() *stores.Directory {
	a.t.Helper()
	d, err := stores.Load(context.Background(), a.pool)
	if err != nil {
		a.t.Fatal(err)
	}
	return d
}

// reload builds the server again on the directory as it is now (sy-api loads it at start).
func (a *apiTest) reload() {
	a.srv = api.New(a.pool, a.dir(), slog.New(slog.NewTextHandler(io.Discard, nil)))
}

// getAll walks a paged list from path to its last page, returning every row under key and the
// number of pages.
func (a *apiTest) getAll(path, key string) ([]map[string]any, int) {
	a.t.Helper()
	var out []map[string]any
	pages := 0
	next := ""
	for {
		p := path
		if next != "" {
			sep := "?"
			if strings.Contains(p, "?") {
				sep = "&"
			}
			p += sep + "cursor=" + url.QueryEscape(next)
		}
		body := a.get(p, 200)
		pages++
		out = append(out, list(body, key)...)
		c, _ := body["next_cursor"].(string)
		if c == "" {
			if body["next_cursor"] != nil {
				a.t.Fatalf("GET %s: next_cursor %v", p, body["next_cursor"])
			}
			return out, pages
		}
		if pages > 50 {
			a.t.Fatalf("GET %s: more than 50 pages", path)
		}
		next = c
	}
}

func TestSearchOrders(t *testing.T) {
	a := newAPITest(t)
	a.exec(`UPDATE orders SET customer_id = 'C-4410001' WHERE order_id IN ('O-40601', 'O-40604')`)
	a.exec(`UPDATE orders SET status = 'cancelled', cancelled_at = $1 WHERE order_id = 'O-40602'`, noon.Add(-time.Hour))

	body := a.get("/v1/orders?store=207&from=2026-06-08&to=2026-06-10", 200)
	if got := field(list(body, "orders"), "order_id"); got != "O-40601,O-40602,O-40603" {
		t.Fatalf("store 207, newest first: %s", got)
	}
	if body["from"] != "2026-06-08T00:00:00Z" || body["to"] != "2026-06-10T00:00:00Z" || body["next_cursor"] != nil || body["limit"] != float64(100) {
		t.Fatalf("page fields: %v", body)
	}
	first := list(body, "orders")[0]
	if first["line_count"] != float64(2) || first["gross_minor"] != float64(2847) || first["customer_id"] != "C-4410001" {
		t.Fatalf("summary %v", first)
	}
	if _, hasLines := first["lines"]; hasLines {
		t.Fatalf("a summary carries lines: %v", first)
	}

	rows, pages := a.getAll("/v1/orders?store=207&from=2026-06-08&to=2026-06-10&limit=1", "orders")
	if field(rows, "order_id") != "O-40601,O-40602,O-40603" || pages != 3 {
		t.Fatalf("paged by one: %s in %d pages", field(rows, "order_id"), pages)
	}
	rows, _ = a.getAll("/v1/orders?from=2026-06-08&to=2026-06-10&limit=2", "orders")
	if field(rows, "order_id") != "O-40601,O-40604,O-40602,O-40603" {
		t.Fatalf("every store, by placement time: %s", field(rows, "order_id"))
	}

	for q, want := range map[string]string{
		"customer=C-4410001&from=2026-01-01&to=2026-12-31":            "O-40601,O-40604",
		"status=cancelled&from=2026-06-08&to=2026-06-10":              "O-40602",
		"status=placed&store=207&from=2026-06-08&to=2026-06-10":       "O-40601,O-40603",
		"sku=SKU-61002&from=2026-06-01&to=2026-06-30":                 "O-40601",
		"fulfilment=HOME_DELIVERY&from=2026-06-09&to=2026-06-10":      "O-40601,O-40604,O-40602",
		"speed=EXPRESS&from=2026-06-08&to=2026-06-10":                 "",
		"store=212&from=2026-06-09T10:00:00Z&to=2026-06-09T11:30:00Z": "O-40604",
	} {
		if got := field(list(a.get("/v1/orders?"+q, 200), "orders"), "order_id"); got != want {
			t.Errorf("%s: %q, want %q", q, got, want)
		}
	}
	cancelled := list(a.get("/v1/orders?status=cancelled&from=2026-06-08&to=2026-06-10", 200), "orders")[0]
	if cancelled["cancelled_at"] != "2026-06-09T11:00:00Z" {
		t.Errorf("cancelled_at %v", cancelled["cancelled_at"])
	}

	a.get("/v1/orders?store=919", 404)
	a.get("/v1/orders?status=open", 400)
	a.get("/v1/orders?fulfilment=home", 400)
	a.get("/v1/orders?from=2026-01-01&to=2026-06-01", 400)                    // 151 days without a selective filter
	a.get("/v1/orders?customer=C-4410001&from=2024-01-01&to=2026-06-01", 400) // longer than 400 days
	page := a.get("/v1/orders?store=207&from=2026-06-08&to=2026-06-10&limit=1", 200)
	a.get("/v1/orders?store=212&from=2026-06-08&to=2026-06-10&cursor="+url.QueryEscape(page["next_cursor"].(string)), 400)
}

func TestRefundsList(t *testing.T) {
	a := newAPITest(t)
	a.exec(`INSERT INTO refunds (refund_id, order_id, amount_minor, currency, reason_code, created_at) VALUES
    ('R-40603', 'O-40604', 999, 'GBP', 'LATE', $1), ('R-40604', 'O-40699', 100, 'EUR', 'GOODWILL', $2)`,
		noon.Add(90*time.Minute), noon.Add(-10*24*time.Hour))
	body := a.get("/v1/refunds?from=2026-06-09&to=2026-06-10", 200)
	rs := list(body, "refunds")
	if field(rs, "refund_id") != "R-40602,R-40603,R-40601" {
		t.Fatalf("newest first: %s", field(rs, "refund_id"))
	}
	if rs[2]["reason_description"] != "Item arrived damaged" || rs[2]["note"] != "carrier confirmed" || rs[1]["currency"] != "GBP" {
		t.Fatalf("rows %v", rs)
	}
	rows, pages := a.getAll("/v1/refunds?from=2026-06-09&to=2026-06-10&limit=2", "refunds")
	if field(rows, "refund_id") != "R-40602,R-40603,R-40601" || pages != 2 {
		t.Fatalf("paged: %s in %d", field(rows, "refund_id"), pages)
	}
	for q, want := range map[string]string{
		"order=O-40601&from=2026-06-09&to=2026-06-10":       "R-40602,R-40601",
		"reason=LATE&from=2026-06-09&to=2026-06-10":         "R-40603",
		"currency=GBP&from=2026-06-09&to=2026-06-10":        "R-40603",
		"from=2026-05-29&to=2026-06-01":                     "R-40604",
		"from=2026-06-01T00:00:00Z&to=2026-06-01T01:00:00Z": "",
	} {
		if got := field(list(a.get("/v1/refunds?"+q, 200), "refunds"), "refund_id"); got != want {
			t.Errorf("%s: %q, want %q", q, got, want)
		}
	}
	a.get("/v1/refunds?reason=late", 400)
	a.get("/v1/refunds?currency=euro", 400)
	a.get("/v1/refunds?from=2026-01-01&to=2026-06-01", 400)

	one := a.get("/v1/refunds/R-40601", 200)
	r, _ := one["refund"].(map[string]any)
	o, _ := one["order"].(map[string]any)
	if r["amount_minor"] != float64(849) || r["created_at"] != "2026-06-09T13:00:00Z" || o["order_id"] != "O-40601" || o["store_id"] != "207" {
		t.Fatalf("refund %v", one)
	}
	if orphan := a.get("/v1/refunds/R-40604", 200); orphan["order"] != nil {
		t.Fatalf("a refund whose order has not landed: %v", orphan)
	}
	a.get("/v1/refunds/R-49999", 404)
}

func TestPayments(t *testing.T) {
	a := newAPITest(t)
	a.exec(`INSERT INTO payments (payment_id, order_id, amount_minor, currency, method, status, occurred_at, card_scheme, three_ds) VALUES
    ('P-40602', 'O-40601', 2847, 'EUR', 'CARD', 'DECLINED', $1, 'VISA', true),
    ('P-40603', 'O-40604', 999, 'GBP', 'CARD', 'CAPTURED', $2, 'MASTERCARD', false),
    ('P-40604', 'O-40602', 1200, 'EUR', 'CASH', 'CAPTURED', $3, NULL, false)`,
		noon.Add(30*time.Second), noon.Add(-time.Hour), noon.Add(-2*time.Hour))
	body := a.get("/v1/payments?from=2026-06-09&to=2026-06-10", 200)
	if got := field(list(body, "payments"), "payment_id"); got != "P-40601,P-40602,P-40603,P-40604" {
		t.Fatalf("newest first: %s", got)
	}
	rows, pages := a.getAll("/v1/payments?from=2026-06-09&to=2026-06-10&limit=3", "payments")
	if len(rows) != 4 || pages != 2 {
		t.Fatalf("paged: %d rows in %d pages", len(rows), pages)
	}
	for q, want := range map[string]string{
		"status=CAPTURED&from=2026-06-09&to=2026-06-10": "P-40601,P-40603,P-40604",
		"method=CASH&from=2026-06-09&to=2026-06-10":     "P-40604",
		"currency=GBP&from=2026-06-09&to=2026-06-10":    "P-40603",
		"order=O-40601&from=2026-06-09&to=2026-06-10":   "P-40601,P-40602",
	} {
		if got := field(list(a.get("/v1/payments?"+q, 200), "payments"), "payment_id"); got != want {
			t.Errorf("%s: %q, want %q", q, got, want)
		}
	}
	a.get("/v1/payments?status=PAID", 400)
	a.get("/v1/payments?method=card", 400)

	one := a.get("/v1/payments/P-40601", 200)
	if p, _ := one["payment"].(map[string]any); p["status"] != "CAPTURED" || p["amount_minor"] != float64(2847) {
		t.Fatalf("payment %v", one)
	}
	if others, _ := one["order_payment_ids"].([]any); len(others) != 1 || others[0] != "P-40602" {
		t.Fatalf("the order's other payments: %v", one["order_payment_ids"])
	}
	a.get("/v1/payments/P-49999", 404)

	sum := a.get("/v1/payments/summary?from=2026-06-09&to=2026-06-10", 200)
	groups := list(sum, "groups")
	if sum["by"] != "status" || sum["count"] != float64(4) || field(groups, "value") != "CAPTURED,DECLINED" || field(groups, "count") != "3,1" {
		t.Fatalf("by status: %v", sum)
	}
	if amt, _ := groups[0]["amount_minor"].(map[string]any); amt["EUR"] != float64(4047) || amt["GBP"] != float64(999) {
		t.Fatalf("captured amounts: %v", groups[0])
	}
	if got := field(list(a.get("/v1/payments/summary?by=scheme&from=2026-06-09&to=2026-06-10", 200), "groups"), "value"); got != ",MASTERCARD,VISA" {
		t.Errorf("by scheme: %q", got)
	}
	if got := field(list(a.get("/v1/payments/summary?by=three_ds&from=2026-06-09&to=2026-06-10", 200), "groups"), "count"); got != "3,1" {
		t.Errorf("by three_ds: %q", got)
	}
	a.get("/v1/payments/summary?by=store", 400)
}

func TestDayAcrossStores(t *testing.T) {
	a := newAPITest(t)
	a.exec(`INSERT INTO stores (id, name, city, country, timezone, currency, opened_on, closed_on) VALUES
    ('221', 'Test 221', 'Leeds', 'GB', 'Europe/London', 'GBP', '2026-06-09', NULL),
    ('209', 'Test 209', 'Vienna', 'AT', 'Europe/Vienna', 'EUR', '2024-01-01', '2026-06-09')`)
	a.reload()
	body := a.get("/v1/days/2026-06-09", 200)
	ss := list(body, "stores")
	if field(ss, "store_id") != "207,212,221" || field(ss, "reported") != "true,true,false" {
		t.Fatalf("stores of the 9th: %v", ss)
	}
	if ss[0]["currency"] != "EUR" || ss[0]["gross_minor"] != float64(4047) || ss[2]["orders"] != float64(0) {
		t.Fatalf("rows %v", ss)
	}
	totals, _ := body["totals"].(map[string]any)
	eur, _ := totals["EUR"].(map[string]any)
	gbp, _ := totals["GBP"].(map[string]any)
	if eur["gross_minor"] != float64(4047) || eur["orders"] != float64(2) || gbp["gross_minor"] != float64(999) ||
		body["stores_reported"] != float64(2) || body["stores_listed"] != float64(3) {
		t.Fatalf("totals %v", body)
	}
	if got := field(list(a.get("/v1/days/2026-06-08", 200), "stores"), "store_id"); got != "207,209,212" {
		t.Errorf("the 8th (221 not yet open, 209 still open): %s", got)
	}
	if got := field(list(a.get("/v1/days/2026-06-09?country=gb", 200), "stores"), "store_id"); got != "212,221" {
		t.Errorf("GB: %s", got)
	}
	if got := field(list(a.get("/v1/days/2026-06-09?currency=EUR", 200), "stores"), "store_id"); got != "207" {
		t.Errorf("EUR: %s", got)
	}
	a.get("/v1/days/June-9", 400)
	a.get("/v1/days/2026-06-09?country=GBR", 400)
}

func TestDeadLetterSummaryAndOne(t *testing.T) {
	a := newAPITest(t)
	// The undecodable orders letter was redriven and filed again.
	a.exec(`INSERT INTO dead_letters (dlq_topic, dlq_partition, dlq_offset, origin_topic, origin_partition, origin_offset, reason, error, consumer, dead_at, envelope) VALUES
    ('dlq.orders-sink', 0, 2, 'orders.v2', 4, 2002, 'undecodable', 'decode: body: short buffer', 'sy-orders', $1, 2)`, noon.Add(time.Hour))
	sum := a.get("/v1/dead-letters/summary", 200)
	groups := list(sum, "groups")
	if sum["count"] != float64(4) || field(groups, "group") != "orders-sink,payments-sink" || field(groups, "count") != "3,1" {
		t.Fatalf("summary %v", sum)
	}
	reasons := list(groups[0], "reasons")
	if field(reasons, "reason") != "invalid,undecodable" || field(reasons, "count") != "1,2" ||
		reasons[1]["first_dead_at"] != "2026-06-09T12:01:00Z" || reasons[1]["last_dead_at"] != "2026-06-09T13:00:00Z" {
		t.Fatalf("orders-sink reasons %v", reasons)
	}
	if p := list(groups[1], "reasons"); p[0]["envelope_v1"] != float64(1) || p[0]["envelope_v2"] != float64(0) {
		t.Fatalf("payments-sink envelopes %v", p)
	}
	if got := a.get("/v1/dead-letters/summary?group=payments-sink", 200); got["count"] != float64(1) {
		t.Errorf("one group: %v", got)
	}
	if got := a.get("/v1/dead-letters/summary?since=2026-06-09T12:30:00Z", 200); got["count"] != float64(1) || got["since"] != "2026-06-09T12:30:00Z" {
		t.Errorf("since: %v", got)
	}

	one := a.get("/v1/dead-letters/dlq.orders-sink/0/1", 200)
	l, _ := one["dead_letter"].(map[string]any)
	same := list(one, "same_origin")
	if l["reason"] != "undecodable" || l["origin_offset"] != float64(2002) || one["group"] != "orders-sink" ||
		field(same, "dlq_offset") != "2" {
		t.Fatalf("letter %v", one)
	}
	if same := list(a.get("/v1/dead-letters/dlq.orders-sink/0/0", 200), "same_origin"); len(same) != 0 {
		t.Fatalf("a letter filed once: %v", same)
	}
	a.get("/v1/dead-letters/dlq.orders-sink/0/9", 404)
	a.get("/v1/dead-letters/orders.v2/0/0", 400)
	a.get("/v1/dead-letters/dlq.orders-sink/x/0", 400)
}

// A real run and its file (finance.Export), served with its file's state, then the file changed
// under it.
func TestFinanceRunAndFile(t *testing.T) {
	a := newAPITest(t)
	dir := t.TempDir()
	t.Setenv("SY_EXPORT_DIR", dir)
	day, _ := eventtime.ParseDay("2026-06-09")
	run, err := finance.Export(context.Background(), a.pool, a.dir(), day, dir)
	if err != nil {
		t.Fatal(err)
	}
	path := "/v1/finance/exports/" + itoa64(run.RunID)
	body := a.get(path, 200)
	file, _ := body["file"].(map[string]any)
	r, _ := body["run"].(map[string]any)
	if file["present"] != true || file["agrees"] != true || len(list(file, "problems")) != 0 || body["latest"] != true ||
		r["day"] != "2026-06-09" || r["order_count"] != float64(run.OrderCount) {
		t.Fatalf("run %v", body)
	}
	older := list(a.get("/v1/finance/exports?from=2026-06-09&to=2026-06-09", 200), "runs")[0]
	if b := a.get("/v1/finance/exports/"+itoa64(int64(older["run_id"].(float64))), 200); b["latest"] != false {
		t.Errorf("an older run of the day is not the latest: %v", b)
	} else if f, _ := b["file"].(map[string]any); f["present"] != false || f["agrees"] != false {
		t.Errorf("a run whose file is elsewhere: %v", f)
	}

	rows, pages := a.getAll(path+"/file?section=orders&limit=2", "rows")
	if len(rows) != run.OrderCount || pages != 2 || rows[0]["store_id"] == nil {
		t.Fatalf("orders section: %d rows in %d pages, want %d: %v", len(rows), pages, run.OrderCount, rows)
	}
	daily := a.get(path+"/file?section=daily", 200)
	if daily["total_rows"] != float64(2) || daily["matches_run"] != true || field(list(daily, "rows"), "store_id") != "207,212" {
		t.Fatalf("daily section: %v", daily)
	}
	a.get(path+"/file?section=totals", 400)
	a.get("/v1/finance/exports/0", 400)
	a.get("/v1/finance/exports/99999", 404)

	// Finance's copy edited by hand: the run no longer agrees, and says how.
	full := filepath.Join(dir, run.Path)
	data, err := os.ReadFile(full)
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimRight(string(data), "\n"), "\n")
	var kept []string
	for _, l := range lines {
		if !strings.HasPrefix(l, "O-40602,") {
			kept = append(kept, l)
		}
	}
	if err := os.WriteFile(full, []byte(strings.Join(kept, "\n")+"\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	file, _ = a.get(path, 200)["file"].(map[string]any)
	problems := list(file, "problems")
	if file["agrees"] != false || field(problems, "what") != "checksum,orders,orders total EUR" {
		t.Fatalf("an edited file: %v", file)
	}
	if problems[2]["want"] != "40.47" || problems[2]["got"] != "28.47" {
		t.Fatalf("the total's problem: %v", problems[2])
	}
	if b := a.get(path+"/file?section=orders", 200); b["matches_run"] != false {
		t.Fatalf("serving an edited file: %v", b)
	}
	if err := os.Remove(full); err != nil {
		t.Fatal(err)
	}
	a.get(path+"/file", 404)
}

func TestReadinessAndStatus(t *testing.T) {
	a := newAPITest(t)
	body := a.get("/readyz", 200)
	if body["status"] != "ready" || field(list(body, "checks"), "name") != "database,directory,tables" {
		t.Fatalf("%v", body)
	}
	st := a.get("/v1/status", 200)
	db, _ := st["database"].(map[string]any)
	dir, _ := st["directory"].(map[string]any)
	if st["service"] != "sy-api" || db["server_version"] == nil || dir["stores"] != float64(2) || dir["warehouses"] != float64(2) {
		t.Fatalf("status %v", st)
	}
	a.exec(`ALTER TABLE reason_codes RENAME TO reason_codes_old`)
	rec := httptest.NewRecorder()
	a.srv.ServeHTTP(rec, httptest.NewRequest("GET", "/readyz", nil))
	if rec.Code != 503 || !strings.Contains(rec.Body.String(), "not ready: tables (missing: reason_codes)") ||
		rec.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("%d %s", rec.Code, rec.Body.String())
	}
}

func TestConditionalRequests(t *testing.T) {
	a := newAPITest(t)
	path := "/v1/orders?store=207&from=2026-06-08&to=2026-06-10"
	do := func(inm string) *httptest.ResponseRecorder {
		req := httptest.NewRequest("GET", path, nil)
		if inm != "" {
			req.Header.Set("If-None-Match", inm)
		}
		rec := httptest.NewRecorder()
		a.srv.ServeHTTP(rec, req)
		return rec
	}
	first := do("")
	tag := first.Header().Get("ETag")
	var body map[string]any
	if err := json.Unmarshal(first.Body.Bytes(), &body); err != nil || tag == "" || first.Header().Get("Cache-Control") != "private, no-cache" {
		t.Fatalf("%d %v %s", first.Code, first.Header(), first.Body.String())
	}
	if again := do(tag); again.Code != 304 || again.Body.Len() != 0 {
		t.Fatalf("unchanged: %d %q", again.Code, again.Body.String())
	}
	a.exec(`UPDATE orders SET gross_minor = 2848 WHERE order_id = 'O-40601'`)
	if changed := do(tag); changed.Code != 200 || changed.Header().Get("ETag") == tag {
		t.Fatalf("changed: %d %s", changed.Code, changed.Header().Get("ETag"))
	}
	// The first release's resources are as they were: no ETag.
	rec := httptest.NewRecorder()
	a.srv.ServeHTTP(rec, httptest.NewRequest("GET", "/v1/orders/O-40601", nil))
	if rec.Code != 200 || rec.Header().Get("ETag") != "" {
		t.Fatalf("GET /v1/orders/{id}: %d %v", rec.Code, rec.Header())
	}
}

func itoa64(n int64) string {
	b, _ := json.Marshal(n)
	return string(b)
}
