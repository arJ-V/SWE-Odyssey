//go:build integration

package orders_test

// The orders store and Validate against a real Postgres. Run with
//
//	go test -tags integration ./internal/orders/
//
// and libpq's environment (PGHOST, PGUSER, PGPASSWORD, PGDATABASE) pointing at a database the test
// may create a schema in: a sandbox's database or a throwaway Postgres. Each test gets a fresh
// schema built by the repository's migrations, in order, and drops it after.

import (
	"context"
	"errors"
	"fmt"
	"math/rand"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"streamyard/internal/deploy"
	"streamyard/internal/orders"
	"streamyard/pkg/stores"
)

const repoRoot = "../.."

// newTestDB returns a pool on a fresh schema holding every migration of the repository and the
// reference data, plus three stores: 201 (Berlin, EUR), 207 (Berlin, EUR) and 212 (London, GBP).
func newTestDB(t *testing.T) *pgxpool.Pool {
	t.Helper()
	if os.Getenv("PGHOST") == "" && os.Getenv("PGDATABASE") == "" {
		t.Skip("no Postgres: set PGHOST/PGDATABASE (libpq environment) to run the integration tests")
	}
	ctx := context.Background()
	schema := fmt.Sprintf("sy_orders_test_%d_%d", os.Getpid(), rand.Intn(1_000_000))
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
	exec(t, pool, string(seed))
	exec(t, pool, `INSERT INTO stores (id, name, city, country, timezone, currency, opened_on) VALUES
    ('201', 'Test 201', 'Berlin', 'DE', 'Europe/Berlin', 'EUR', '2024-03-01'),
    ('207', 'Test 207', 'Berlin', 'DE', 'Europe/Berlin', 'EUR', '2024-03-01'),
    ('212', 'Test 212', 'London', 'GB', 'Europe/London', 'GBP', '2024-05-01')`)
	return pool
}

func exec(t *testing.T, pool *pgxpool.Pool, sql string, args ...any) {
	t.Helper()
	if _, err := pool.Exec(context.Background(), sql, args...); err != nil {
		t.Fatalf("%s: %v", strings.SplitN(strings.TrimSpace(sql), "\n", 2)[0], err)
	}
}

func directory(t *testing.T, pool *pgxpool.Pool) *stores.Directory {
	t.Helper()
	dir, err := stores.Load(context.Background(), pool)
	if err != nil {
		t.Fatal(err)
	}
	return dir
}

func row(id, store string, at time.Time, lines ...orders.Line) orders.Row {
	r := orders.Row{OrderID: id, StoreID: store, PlacedAt: at, Currency: "EUR", Fulfilment: "STORE_PICKUP",
		DeliverySpeed: "STANDARD", Status: "placed", Source: orders.SourceAvro, Lines: lines}
	if store == "212" {
		r.Currency = "GBP"
	}
	for _, l := range lines {
		r.GrossMinor += l.LineTotalMinor
	}
	return r
}

func line(no int, sku string, qty int, unit int64) orders.Line {
	return orders.Line{LineNo: no, SKU: sku, Qty: qty, UnitPriceMinor: unit, LineTotalMinor: unit * int64(qty)}
}

var noon = time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)

func TestValidate(t *testing.T) {
	pool := newTestDB(t)
	dir := directory(t, pool)
	ok := row("O-41001", "207", noon, line(1, "SKU-20411", 2, 999), line(2, "SKU-31877", 1, 849))
	if err := orders.Validate(ok, dir); err != nil {
		t.Fatalf("a valid order: %v", err)
	}
	for _, tc := range []struct {
		name string
		edit func(r *orders.Row)
		want string
	}{
		{"unknown store", func(r *orders.Row) { r.StoreID = "919" }, `unknown store "919"`},
		{"currency of another store", func(r *orders.Row) { r.Currency = "GBP" }, "currency GBP at store 207 (which takes EUR)"},
		{"no lines", func(r *orders.Row) { r.Lines, r.GrossMinor = nil, 0 }, "no lines"},
		{"negative total", func(r *orders.Row) { r.GrossMinor = -1 }, "negative total -1"},
		{"zero quantity", func(r *orders.Row) { r.Lines[1].Qty = 0 }, "line 2 has quantity 0"},
		{"negative quantity", func(r *orders.Row) { r.Lines[0].Qty = -2 }, "line 1 has quantity -2"},
		{"total not the sum of its lines", func(r *orders.Row) { r.GrossMinor++ }, "total 2848 is not the sum of its lines (2847)"},
	} {
		r := ok
		r.Lines = append([]orders.Line(nil), ok.Lines...)
		tc.edit(&r)
		err := orders.Validate(r, dir)
		if !errors.Is(err, orders.ErrInvalid) {
			t.Errorf("%s: %v, want ErrInvalid", tc.name, err)
			continue
		}
		if !strings.Contains(err.Error(), tc.want) {
			t.Errorf("%s: %q, want it to say %q", tc.name, err, tc.want)
		}
	}
}

// A free order (every line at zero) is valid: the total is the sum of its lines.
func TestValidateAcceptsAZeroTotal(t *testing.T) {
	pool := newTestDB(t)
	r := row("O-41002", "212", noon, line(1, "SKU-90001", 1, 0))
	if err := orders.Validate(r, directory(t, pool)); err != nil {
		t.Fatal(err)
	}
}

func TestUpsertAndGet(t *testing.T) {
	pool := newTestDB(t)
	ctx := context.Background()
	p, off, id := int32(2), int64(5501), int32(4)
	dev, did := "TILL", "T207-01"
	r := row("O-41003", "207", noon, line(1, "SKU-20411", 2, 999), line(2, "SKU-31877", 1, 849))
	r.SrcPartition, r.SrcOffset, r.SchemaID, r.DeviceType, r.DeviceID = &p, &off, &id, &dev, &did
	if err := orders.Upsert(ctx, pool, r); err != nil {
		t.Fatal(err)
	}
	got, err := orders.Get(ctx, pool, "O-41003")
	if err != nil {
		t.Fatal(err)
	}
	if got.StoreID != "207" || got.GrossMinor != 2847 || got.Currency != "EUR" || got.Status != "placed" ||
		got.Fulfilment != "STORE_PICKUP" || got.Source != orders.SourceAvro {
		t.Errorf("row %+v", got)
	}
	if !got.PlacedAt.Equal(noon) {
		t.Errorf("placed_at %s", got.PlacedAt)
	}
	if got.SrcPartition == nil || *got.SrcPartition != 2 || got.SrcOffset == nil || *got.SrcOffset != 5501 || got.SchemaID == nil || *got.SchemaID != 4 {
		t.Errorf("provenance %v %v %v", got.SrcPartition, got.SrcOffset, got.SchemaID)
	}
	if got.DeviceType == nil || *got.DeviceType != "TILL" || got.DeviceID == nil || *got.DeviceID != "T207-01" {
		t.Errorf("device %v %v", got.DeviceType, got.DeviceID)
	}
	if len(got.Lines) != 2 || got.Lines[0].LineNo != 1 || got.Lines[1].SKU != "SKU-31877" {
		t.Errorf("lines %+v", got.Lines)
	}
}

// Landing the same record twice leaves the same rows (H2i); a record landed again with fewer
// lines replaces the lines rather than adding to them.
func TestUpsertIsIdempotent(t *testing.T) {
	pool := newTestDB(t)
	ctx := context.Background()
	r := row("O-41004", "201", noon, line(1, "SKU-1", 1, 100), line(2, "SKU-2", 2, 50), line(3, "SKU-3", 1, 25))
	for i := 0; i < 3; i++ {
		if err := orders.Upsert(ctx, pool, r); err != nil {
			t.Fatal(err)
		}
	}
	if n := count(t, pool, `SELECT count(*) FROM order_lines WHERE order_id = 'O-41004'`); n != 3 {
		t.Fatalf("%d lines after landing three times, want 3", n)
	}
	r = row("O-41004", "201", noon, line(1, "SKU-1", 1, 100))
	if err := orders.Upsert(ctx, pool, r); err != nil {
		t.Fatal(err)
	}
	got, err := orders.Get(ctx, pool, "O-41004")
	if err != nil {
		t.Fatal(err)
	}
	if len(got.Lines) != 1 || got.GrossMinor != 100 {
		t.Fatalf("after landing with one line: %d lines, gross %d", len(got.Lines), got.GrossMinor)
	}
	if n := count(t, pool, `SELECT count(*) FROM orders`); n != 1 {
		t.Fatalf("%d orders, want 1", n)
	}
}

func count(t *testing.T, pool *pgxpool.Pool, sql string) int {
	t.Helper()
	var n int
	if err := pool.QueryRow(context.Background(), sql).Scan(&n); err != nil {
		t.Fatal(err)
	}
	return n
}

func TestGetOfAnUnknownOrder(t *testing.T) {
	pool := newTestDB(t)
	if _, err := orders.Get(context.Background(), pool, "O-49999"); !errors.Is(err, orders.ErrNotFound) {
		t.Fatalf("%v, want ErrNotFound", err)
	}
}

func TestCancel(t *testing.T) {
	pool := newTestDB(t)
	ctx := context.Background()
	if err := orders.Upsert(ctx, pool, row("O-41005", "207", noon, line(1, "SKU-1", 1, 100))); err != nil {
		t.Fatal(err)
	}
	at := noon.Add(17 * time.Minute)
	if err := orders.Cancel(ctx, pool, "O-41005", at); err != nil {
		t.Fatal(err)
	}
	got, err := orders.Get(ctx, pool, "O-41005")
	if err != nil {
		t.Fatal(err)
	}
	if got.Status != "cancelled" || got.CancelledAt == nil || !got.CancelledAt.Equal(at) {
		t.Fatalf("status %s, cancelled_at %v", got.Status, got.CancelledAt)
	}
}

// Landing an order again (a replay, a redelivery) must not undo its cancellation.
func TestACancelledOrderStaysCancelled(t *testing.T) {
	pool := newTestDB(t)
	ctx := context.Background()
	r := row("O-41006", "207", noon, line(1, "SKU-1", 1, 100))
	if err := orders.Upsert(ctx, pool, r); err != nil {
		t.Fatal(err)
	}
	if err := orders.Cancel(ctx, pool, "O-41006", noon.Add(time.Hour)); err != nil {
		t.Fatal(err)
	}
	if err := orders.Upsert(ctx, pool, r); err != nil {
		t.Fatal(err)
	}
	got, err := orders.Get(ctx, pool, "O-41006")
	if err != nil {
		t.Fatal(err)
	}
	if got.Status != "cancelled" {
		t.Fatalf("status %s after landing the order again, want cancelled", got.Status)
	}
}

// A cancellation that arrives before its order is not lost: Cancel reports ErrNotFound, which is
// not a permanent error, so the runner retries it until the placement has landed.
func TestCancelBeforeThePlacementIsRetryable(t *testing.T) {
	pool := newTestDB(t)
	err := orders.Cancel(context.Background(), pool, "O-41007", noon)
	if !errors.Is(err, orders.ErrNotFound) {
		t.Fatalf("%v, want ErrNotFound", err)
	}
	if errors.Is(err, orders.ErrInvalid) {
		t.Fatal("a cancellation ahead of its order must not be dead-lettered as invalid")
	}
}

func TestByStore(t *testing.T) {
	pool := newTestDB(t)
	ctx := context.Background()
	for i, at := range []time.Time{noon.Add(-25 * time.Hour), noon.Add(-2 * time.Hour), noon.Add(-time.Hour), noon} {
		if err := orders.Upsert(ctx, pool, row(fmt.Sprintf("O-4101%d", i), "201", at, line(1, "SKU-1", 1, 100))); err != nil {
			t.Fatal(err)
		}
	}
	if err := orders.Upsert(ctx, pool, row("O-41020", "207", noon.Add(-time.Hour), line(1, "SKU-1", 1, 100))); err != nil {
		t.Fatal(err)
	}
	got, err := orders.ByStore(ctx, pool, "201", noon.Add(-24*time.Hour), noon, 10)
	if err != nil {
		t.Fatal(err)
	}
	if ids(got) != "O-41012,O-41011" {
		t.Fatalf("store 201 in the day before noon: %s, want the two inside [from, to), newest first", ids(got))
	}
	got, err = orders.ByStore(ctx, pool, "201", noon.Add(-48*time.Hour), noon.Add(time.Second), 2)
	if err != nil {
		t.Fatal(err)
	}
	if ids(got) != "O-41013,O-41012" {
		t.Fatalf("limit 2: %s", ids(got))
	}
	if got[0].Lines != nil {
		t.Errorf("ByStore reads the orders only, not their lines: %+v", got[0].Lines)
	}
}

func ids(rows []orders.Row) string {
	var out []string
	for _, r := range rows {
		out = append(out, r.OrderID)
	}
	return strings.Join(out, ",")
}

func TestBySKU(t *testing.T) {
	pool := newTestDB(t)
	ctx := context.Background()
	for i, at := range []time.Time{noon.Add(-3 * time.Hour), noon, noon.Add(-time.Hour)} {
		r := row(fmt.Sprintf("O-4103%d", i), "212", at, line(1, "SKU-77001", 1, 450), line(2, "SKU-77002", 1, 50))
		if err := orders.Upsert(ctx, pool, r); err != nil {
			t.Fatal(err)
		}
	}
	if err := orders.Upsert(ctx, pool, row("O-41039", "212", noon, line(1, "SKU-77002", 1, 50))); err != nil {
		t.Fatal(err)
	}
	got, err := orders.BySKU(ctx, pool, "SKU-77001", 10)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(got, ",") != "O-41031,O-41032,O-41030" {
		t.Fatalf("orders with SKU-77001: %v, want newest first", got)
	}
	got, err = orders.BySKU(ctx, pool, "SKU-77001", 1)
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 {
		t.Fatalf("limit 1: %v", got)
	}
	got, err = orders.BySKU(ctx, pool, "SKU-00000", 10)
	if err != nil || len(got) != 0 {
		t.Fatalf("an unknown SKU: %v %v", got, err)
	}
}
