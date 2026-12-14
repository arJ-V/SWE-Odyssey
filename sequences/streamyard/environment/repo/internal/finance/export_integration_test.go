//go:build integration

package finance_test

// The finance export against a real Postgres (go test -tags integration, libpq's environment
// pointing at a database the test may create a schema in). The file is a contract with finance
// (ADR 0011): its sections, the columns finance reconciles on, the day each section is cut by
// (store-local for orders, UTC for refunds), and the run row that records its checksum and
// totals. The sixth column of the orders section is not pinned here: what an order's discounts
// are reported as is finance's to agree, not this test's.

import (
	"context"
	"crypto/sha256"
	"encoding/csv"
	"encoding/hex"
	"fmt"
	"math/rand"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/internal/deploy"
	"streamyard/internal/finance"
	"streamyard/internal/orders"
	"streamyard/internal/refunds"
	"streamyard/pkg/eventtime"
	"streamyard/pkg/stores"
)

const repoRoot = "../.."

// newTestDB returns a pool on a fresh schema built by the repository's migrations, with the
// reference data and three stores: 201 (Berlin, EUR), 209 (Vienna, EUR), 212 (London, GBP).
func newTestDB(t *testing.T) *pgxpool.Pool {
	t.Helper()
	if os.Getenv("PGHOST") == "" && os.Getenv("PGDATABASE") == "" {
		t.Skip("no Postgres: set PGHOST/PGDATABASE (libpq environment) to run the integration tests")
	}
	ctx := context.Background()
	schema := fmt.Sprintf("sy_finance_test_%d_%d", os.Getpid(), rand.Intn(1_000_000))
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
	for _, sql := range []string{string(seed), `INSERT INTO stores (id, name, city, country, timezone, currency, opened_on) VALUES
    ('201', 'Test 201', 'Berlin', 'DE', 'Europe/Berlin', 'EUR', '2024-03-01'),
    ('209', 'Test 209', 'Vienna', 'AT', 'Europe/Vienna', 'EUR', '2024-03-01'),
    ('212', 'Test 212', 'London', 'GB', 'Europe/London', 'GBP', '2024-05-01')`} {
		if _, err := pool.Exec(ctx, sql); err != nil {
			t.Fatal(err)
		}
	}
	return pool
}

type world struct {
	t    *testing.T
	pool *pgxpool.Pool
	out  string
}

func newWorld(t *testing.T) *world {
	return &world{t: t, pool: newTestDB(t), out: t.TempDir()}
}

func (w *world) order(id, store, at string, gross int64) {
	w.t.Helper()
	placed, err := time.Parse(time.RFC3339, at)
	if err != nil {
		w.t.Fatal(err)
	}
	cur := "EUR"
	if store == "212" {
		cur = "GBP"
	}
	r := orders.Row{OrderID: id, StoreID: store, PlacedAt: placed, Currency: cur, GrossMinor: gross, Fulfilment: "OTHER",
		DeliverySpeed: "STANDARD", Status: "placed", Source: orders.SourceAvro,
		Lines: []orders.Line{{LineNo: 1, SKU: "SKU-1", Qty: 1, UnitPriceMinor: gross, LineTotalMinor: gross}}}
	if err := orders.Upsert(context.Background(), w.pool, r); err != nil {
		w.t.Fatal(err)
	}
}

func (w *world) refund(id, orderID, at, currency string, amount int64) {
	w.t.Helper()
	created, err := time.Parse(time.RFC3339, at)
	if err != nil {
		w.t.Fatal(err)
	}
	r := refunds.Row{RefundID: id, OrderID: orderID, AmountMinor: amount, Currency: currency, ReasonCode: "DAMAGED", CreatedAt: created}
	if err := refunds.Insert(context.Background(), w.pool, r); err != nil {
		w.t.Fatal(err)
	}
}

func (w *world) daily(store, day string, n int, gross int64, currency *string) {
	w.t.Helper()
	if _, err := w.pool.Exec(context.Background(), `INSERT INTO store_daily_totals (store_id, day, orders, gross_minor, currency)
VALUES ($1, $2, $3, $4, $5)`, store, day, n, gross, currency); err != nil {
		w.t.Fatal(err)
	}
}

func (w *world) export(day string) (*finance.Run, [][]string) {
	w.t.Helper()
	d, err := eventtime.ParseDay(day)
	if err != nil {
		w.t.Fatal(err)
	}
	dir, err := stores.Load(context.Background(), w.pool)
	if err != nil {
		w.t.Fatal(err)
	}
	run, err := finance.Export(context.Background(), w.pool, dir, d, w.out)
	if err != nil {
		w.t.Fatal(err)
	}
	data, err := os.ReadFile(filepath.Join(w.out, run.Path))
	if err != nil {
		w.t.Fatal(err)
	}
	rd := csv.NewReader(strings.NewReader(string(data)))
	rd.FieldsPerRecord = -1
	recs, err := rd.ReadAll()
	if err != nil {
		w.t.Fatalf("the export is not CSV: %v", err)
	}
	return run, recs
}

// sections splits an export into its sections by name: header row first, then the data rows.
func sections(t *testing.T, recs [][]string) (title []string, out map[string][][]string, order []string) {
	t.Helper()
	if len(recs) == 0 {
		t.Fatal("empty export")
	}
	title, out = recs[0], map[string][][]string{}
	cur := ""
	for _, r := range recs[1:] {
		if len(r) == 2 && r[0] == "section" {
			cur = r[1]
			order = append(order, cur)
			continue
		}
		if cur == "" {
			t.Fatalf("row before the first section: %v", r)
		}
		out[cur] = append(out[cur], r)
	}
	return title, out, order
}

func column(rows [][]string, i int) []string {
	var out []string
	for _, r := range rows[1:] {
		out = append(out, r[i])
	}
	return out
}

func TestTheExportFilesSectionsAndColumns(t *testing.T) {
	w := newWorld(t)
	w.order("O-40101", "201", "2026-06-09T10:00:00Z", 1999)
	w.refund("R-40101", "O-40101", "2026-06-09T15:00:00Z", "EUR", 500)
	w.daily("201", "2026-06-09", 1, 1999, nil)
	_, recs := w.export("2026-06-09")
	title, secs, order := sections(t, recs)
	if strings.Join(title, ",") != "# streamyard finance export,2026-06-09" {
		t.Errorf("title row %q", title)
	}
	if strings.Join(order, ",") != "orders,refunds,daily" {
		t.Fatalf("sections %v, want orders, refunds, daily", order)
	}
	ord := secs["orders"]
	if len(ord[0]) != 6 || strings.Join(ord[0][:5], ",") != "order_id,store_id,placed_at,currency,gross_minor" {
		t.Errorf("orders header %v", ord[0])
	}
	if strings.Join(secs["refunds"][0], ",") != "refund_id,order_id,created_at,currency,amount_minor,reason_code" {
		t.Errorf("refunds header %v", secs["refunds"][0])
	}
	if strings.Join(secs["daily"][0], ",") != "store_id,day,currency,orders,gross_minor" {
		t.Errorf("daily header %v", secs["daily"][0])
	}
	if got := ord[1]; len(got) != 6 || strings.Join(got[:5], ",") != "O-40101,201,2026-06-09T10:00:00Z,EUR,1999" {
		t.Errorf("order row %v", got)
	}
	if got := secs["refunds"][1]; strings.Join(got, ",") != "R-40101,O-40101,2026-06-09T15:00:00Z,EUR,500,DAMAGED" {
		t.Errorf("refund row %v", got)
	}
	if got := secs["daily"][1]; strings.Join(got, ",") != "201,2026-06-09,EUR,1,1999" {
		t.Errorf("daily row %v", got)
	}
}

// Orders are cut by each store's local day: half past midnight in Berlin is the evening before
// in UTC, and belongs to the Berlin day that has just begun.
func TestOrdersAreCutByTheStoresLocalDay(t *testing.T) {
	w := newWorld(t)
	w.order("O-40111", "201", "2026-06-08T22:30:00Z", 100) // 00:30 on the 9th in Berlin: in
	w.order("O-40112", "201", "2026-06-09T21:59:59Z", 200) // 23:59:59 on the 9th in Berlin: in
	w.order("O-40113", "201", "2026-06-09T22:00:00Z", 300) // midnight in Berlin: the 10th
	w.order("O-40114", "201", "2026-06-08T21:59:00Z", 400) // the 8th in Berlin
	w.order("O-40121", "212", "2026-06-08T23:30:00Z", 500) // 00:30 on the 9th in London: in
	w.order("O-40122", "212", "2026-06-09T23:30:00Z", 600) // 00:30 on the 10th in London
	run, recs := w.export("2026-06-09")
	_, secs, _ := sections(t, recs)
	if got := strings.Join(column(secs["orders"], 0), ","); got != "O-40111,O-40112,O-40121" {
		t.Fatalf("orders of the 9th: %s", got)
	}
	if run.OrderCount != 3 || run.OrdersGross["EUR"] != 300 || run.OrdersGross["GBP"] != 500 {
		t.Fatalf("run: %d orders, gross %v", run.OrderCount, run.OrdersGross)
	}
}

// The last Sunday of October has 25 hours in Berlin and London: an order in the repeated hour,
// and one late that evening, are still that day's.
func TestTheLongDayAtTheEndOfSummerTime(t *testing.T) {
	w := newWorld(t)
	w.order("O-40131", "201", "2026-10-25T00:30:00Z", 100) // 02:30 CEST, the first 02:30
	w.order("O-40132", "201", "2026-10-25T01:30:00Z", 200) // 02:30 CET, the second
	w.order("O-40133", "201", "2026-10-25T22:30:00Z", 300) // 23:30 CET: still the 25th
	w.order("O-40134", "201", "2026-10-25T23:00:00Z", 400) // midnight CET: the 26th
	w.order("O-40135", "212", "2026-10-25T23:30:00Z", 500) // 23:30 GMT: still the 25th
	_, recs := w.export("2026-10-25")
	_, secs, _ := sections(t, recs)
	if got := strings.Join(column(secs["orders"], 0), ","); got != "O-40131,O-40132,O-40133,O-40135" {
		t.Fatalf("orders of 2026-10-25: %s", got)
	}
}

func TestOrdersAreListedByStoreThenTimeAndCancelledOnesLeftOut(t *testing.T) {
	w := newWorld(t)
	w.order("O-40143", "212", "2026-06-09T08:00:00Z", 100)
	w.order("O-40142", "209", "2026-06-09T09:00:00Z", 100)
	w.order("O-40141", "209", "2026-06-09T08:00:00Z", 100)
	w.order("O-40145", "201", "2026-06-09T12:00:00Z", 100)
	w.order("O-40144", "201", "2026-06-09T12:00:00Z", 100)
	w.order("O-40146", "201", "2026-06-09T13:00:00Z", 999)
	if err := orders.Cancel(context.Background(), w.pool, "O-40146", time.Date(2026, 6, 9, 13, 5, 0, 0, time.UTC)); err != nil {
		t.Fatal(err)
	}
	run, recs := w.export("2026-06-09")
	_, secs, _ := sections(t, recs)
	if got := strings.Join(column(secs["orders"], 0), ","); got != "O-40144,O-40145,O-40141,O-40142,O-40143" {
		t.Fatalf("order rows: %s, want by store, then time, then id; no cancelled order", got)
	}
	if run.OrderCount != 5 || run.OrdersGross["EUR"] != 400 {
		t.Fatalf("run %d orders, %v", run.OrderCount, run.OrdersGross)
	}
}

// Refunds are booked by UTC day, as payments books them, whatever the store's zone.
func TestRefundsAreCutByTheUTCDay(t *testing.T) {
	w := newWorld(t)
	w.refund("R-40151", "O-40001", "2026-06-08T23:50:00Z", "EUR", 100)
	w.refund("R-40152", "O-40002", "2026-06-09T00:10:00Z", "EUR", 200)
	w.refund("R-40153", "O-40003", "2026-06-09T23:59:59Z", "GBP", 300)
	w.refund("R-40154", "O-40004", "2026-06-10T00:00:00Z", "GBP", 400)
	run, recs := w.export("2026-06-09")
	_, secs, _ := sections(t, recs)
	if got := strings.Join(column(secs["refunds"], 0), ","); got != "R-40152,R-40153" {
		t.Fatalf("refunds of the 9th: %s", got)
	}
	if run.RefundCount != 2 || run.Refunds["EUR"] != 200 || run.Refunds["GBP"] != 300 {
		t.Fatalf("run: %d refunds, %v", run.RefundCount, run.Refunds)
	}
}

// The daily section is store_daily_totals as it stands; a row from before the currency column
// was filled takes its store's currency.
func TestTheDailySection(t *testing.T) {
	w := newWorld(t)
	gbp := "GBP"
	w.daily("212", "2026-06-09", 41, 102233, &gbp)
	w.daily("201", "2026-06-09", 12, 45990, nil)
	w.daily("209", "2026-06-08", 7, 1000, nil)
	run, recs := w.export("2026-06-09")
	_, secs, _ := sections(t, recs)
	rows := secs["daily"][1:]
	if len(rows) != 2 || strings.Join(rows[0], ",") != "201,2026-06-09,EUR,12,45990" || strings.Join(rows[1], ",") != "212,2026-06-09,GBP,41,102233" {
		t.Fatalf("daily rows %v", rows)
	}
	if run.DailyGross["EUR"] != 45990 || run.DailyGross["GBP"] != 102233 {
		t.Fatalf("daily gross %v", run.DailyGross)
	}
}

func TestAnEmptyDay(t *testing.T) {
	w := newWorld(t)
	run, recs := w.export("2026-06-09")
	_, secs, order := sections(t, recs)
	if len(order) != 3 || len(secs["orders"]) != 1 || len(secs["refunds"]) != 1 || len(secs["daily"]) != 1 {
		t.Fatalf("an empty day: sections %v, %v", order, secs)
	}
	if run.OrderCount != 0 || run.RefundCount != 0 || len(run.OrdersGross) != 0 {
		t.Fatalf("run %+v", run)
	}
}

// The run row is what finance reconciles against: the file's checksum, its path under the export
// directory, and its totals per currency.
func TestTheRunRecordsTheFile(t *testing.T) {
	w := newWorld(t)
	w.order("O-40161", "209", "2026-06-09T10:00:00Z", 1500)
	w.order("O-40162", "212", "2026-06-09T10:00:00Z", 2500)
	w.refund("R-40161", "O-40161", "2026-06-09T11:00:00Z", "EUR", 1500)
	run, _ := w.export("2026-06-09")
	if run.Path != filepath.Join("2026-06-09", fmt.Sprintf("run-%d.csv", run.RunID)) {
		t.Errorf("path %s", run.Path)
	}
	data, err := os.ReadFile(filepath.Join(w.out, run.Path))
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(data)
	if run.SHA256 != hex.EncodeToString(sum[:]) {
		t.Errorf("sha256 %s does not match the file", run.SHA256)
	}
	var path, sha string
	var n, r int
	var og, rt map[string]int64
	err = w.pool.QueryRow(context.Background(), `SELECT file_path, file_sha256, order_count, refund_count, orders_gross, refunds_total
FROM finance_export_runs WHERE run_id = $1`, run.RunID).Scan(&path, &sha, &n, &r, &og, &rt)
	if err != nil {
		t.Fatal(err)
	}
	if path != run.Path || sha != run.SHA256 || n != 2 || r != 1 || og["EUR"] != 1500 || og["GBP"] != 2500 || rt["EUR"] != 1500 {
		t.Fatalf("run row: %s %s %d %d %v %v", path, sha, n, r, og, rt)
	}
}

// Re-running a day writes a new run and leaves the old one as it was; finance takes the latest.
func TestReRunningADay(t *testing.T) {
	w := newWorld(t)
	w.order("O-40171", "201", "2026-06-09T10:00:00Z", 1000)
	first, _ := w.export("2026-06-09")
	w.order("O-40172", "201", "2026-06-09T11:00:00Z", 2000)
	second, _ := w.export("2026-06-09")
	if second.RunID == first.RunID || second.Path == first.Path {
		t.Fatalf("the second run overwrote the first: %d %s", second.RunID, second.Path)
	}
	old, err := os.ReadFile(filepath.Join(w.out, first.Path))
	if err != nil {
		t.Fatal(err)
	}
	if sum := sha256.Sum256(old); hex.EncodeToString(sum[:]) != first.SHA256 {
		t.Fatal("the first run's file changed")
	}
	if first.SHA256 == second.SHA256 {
		t.Fatal("two different exports have one checksum")
	}
	d, _ := eventtime.ParseDay("2026-06-09")
	latest, err := finance.Latest(context.Background(), w.pool, d)
	if err != nil {
		t.Fatal(err)
	}
	if latest == nil || latest.RunID != second.RunID || latest.OrderCount != 2 || latest.OrdersGross["EUR"] != 3000 || latest.SHA256 != second.SHA256 {
		t.Fatalf("latest %+v, want the second run", latest)
	}
}

// The same data exports to the same bytes: a re-export that finds nothing new is recognisable by
// its checksum alone.
func TestTheExportIsDeterministic(t *testing.T) {
	w := newWorld(t)
	w.order("O-40181", "212", "2026-06-09T10:00:00Z", 1000)
	w.order("O-40182", "201", "2026-06-09T10:00:00Z", 1000)
	w.refund("R-40181", "O-40181", "2026-06-09T12:00:00Z", "GBP", 100)
	a, _ := w.export("2026-06-09")
	b, _ := w.export("2026-06-09")
	if a.SHA256 != b.SHA256 {
		t.Fatalf("two exports of unchanged data differ: %s %s", a.SHA256, b.SHA256)
	}
}

func TestLatestOfADayWithoutARun(t *testing.T) {
	w := newWorld(t)
	d, _ := eventtime.ParseDay("2026-06-01")
	run, err := finance.Latest(context.Background(), w.pool, d)
	if err != nil || run != nil {
		t.Fatalf("%+v %v, want no run and no error", run, err)
	}
}
