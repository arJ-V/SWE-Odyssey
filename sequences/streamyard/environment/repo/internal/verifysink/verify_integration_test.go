//go:build integration

package verifysink

// verify-sink end to end (go test -tags integration): records on an in-memory cluster, the sink's
// table in a fresh schema of a real Postgres, the specs as shipped. What a run reports (missing,
// differing rows), the range it reads (up to the group's committed offsets by default, or a
// window of broker time) and the summary line people and runbooks read.

import (
	"context"
	"fmt"
	"math/rand"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kgo"

	avroorders "streamyard/gen/avro/orders"
	avropayments "streamyard/gen/avro/payments"
	"streamyard/internal/deploy"
	"streamyard/internal/orders"
	"streamyard/pkg/codec"
	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/stores"
)

func vsTestDB(t *testing.T) *pgxpool.Pool {
	t.Helper()
	if os.Getenv("PGHOST") == "" && os.Getenv("PGDATABASE") == "" {
		t.Skip("no Postgres: set PGHOST/PGDATABASE (libpq environment) to run the integration tests")
	}
	ctx := context.Background()
	schema := fmt.Sprintf("sy_verifysink_test_%d_%d", os.Getpid(), rand.Intn(1_000_000))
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
	ms, err := deploy.LoadMigrations(vsRepoRoot)
	if err != nil {
		t.Fatal(err)
	}
	for _, m := range ms {
		if _, err := pool.Exec(ctx, m.SQL); err != nil {
			t.Fatalf("migration %s: %v", m.Name, err)
		}
	}
	seed, err := os.ReadFile(vsRepoRoot + "/db/seed/reference.sql")
	if err != nil {
		t.Fatal(err)
	}
	for _, sql := range []string{string(seed), `INSERT INTO stores (id, name, city, country, timezone, currency, opened_on) VALUES
    ('207', 'Test 207', 'Berlin', 'DE', 'Europe/Berlin', 'EUR', '2024-03-01'),
    ('212', 'Test 212', 'London', 'GB', 'Europe/London', 'GBP', '2024-05-01')`} {
		if _, err := pool.Exec(ctx, sql); err != nil {
			t.Fatal(err)
		}
	}
	return pool
}

var vsNoon = time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)

func vsPayment(id string, status avropayments.PaymentStatus, minute int) avropayments.Payment {
	return avropayments.Payment{PaymentID: id, OrderID: "O-4" + id[3:], AmountMinor: 1000, Currency: "EUR",
		Method: avropayments.PaymentMethodWallet, Status: status, OccurredAt: vsNoon.Add(time.Duration(minute) * time.Minute)}
}

func vsLandPayment(t *testing.T, pool *pgxpool.Pool, p avropayments.Payment) {
	t.Helper()
	if _, err := pool.Exec(context.Background(), `INSERT INTO payments (payment_id, order_id, amount_minor, currency, method, status, occurred_at)
VALUES ($1, $2, $3, $4, $5, $6, $7)`, p.PaymentID, p.OrderID, p.AmountMinor, p.Currency, string(p.Method), string(p.Status), p.OccurredAt); err != nil {
		t.Fatal(err)
	}
}

func vsProduce(t *testing.T, c *consumetest.Cluster, topic string, partition int32, at time.Time, key string, value []byte) {
	t.Helper()
	cl := c.Client(t, kgo.RecordPartitioner(kgo.ManualPartitioner()))
	rec := &kgo.Record{Topic: topic, Partition: partition, Key: []byte(key), Value: value, Timestamp: at}
	if err := cl.ProduceSync(context.Background(), rec).FirstErr(); err != nil {
		t.Fatal(err)
	}
}

func TestVerifyPaymentsReportsMissingAndDifferingRows(t *testing.T) {
	pool := vsTestDB(t)
	spec, err := LoadSpec("payments")
	if err != nil {
		t.Fatal(err)
	}
	c := consumetest.New(t, map[string]int32{spec.Topic: 2})
	reg := vsSchemas{204: vsSchemaFile(t, "payments.v1-value", 4)}
	events := []struct {
		p    avropayments.Payment
		part int32
	}{
		{vsPayment("P-40301", avropayments.PaymentStatusAuthorised, 0), 0},
		{vsPayment("P-40301", avropayments.PaymentStatusCaptured, 1), 0},
		{vsPayment("P-40302", avropayments.PaymentStatusAuthorised, 0), 1},
		{vsPayment("P-40303", avropayments.PaymentStatusDeclined, 0), 1},
	}
	for _, e := range events {
		vsProduce(t, c, spec.Topic, e.part, e.p.OccurredAt, e.p.OrderID, vsEncode(t, reg, 204, e.p))
	}
	c.Seed(t, spec.Group, spec.Topic, map[int32]int64{0: 2, 1: 2}, "")
	vsLandPayment(t, pool, events[1].p)                                               // captured: matches
	vsLandPayment(t, pool, vsPayment("P-40302", avropayments.PaymentStatusVoided, 3)) // differs
	var out strings.Builder
	res, err := Verify(context.Background(), spec, pool, &Env{Writers: codec.NewWriters(reg)}, Options{}, &out)
	if err != nil {
		t.Fatal(err)
	}
	if res.OK() || res.Records != 4 || res.Expected != 3 || res.Matched != 1 {
		t.Fatalf("result %+v", res)
	}
	if strings.Join(res.Missing, ",") != "P-40303" {
		t.Errorf("missing %v", res.Missing)
	}
	if len(res.Differ) != 1 || res.Differ[0] != "P-40302 (status: table VOIDED, topic AUTHORISED)" {
		t.Errorf("differ %v", res.Differ)
	}
	text := out.String()
	for _, want := range []string{
		"verify-sink payments: 4 records, 3 rows expected, 1 match, 1 missing, 1 differ, 0 should not exist\n",
		"  missing: P-40303\n",
		"  differs: P-40302 (status: table VOIDED, topic AUTHORISED)\n",
	} {
		if !strings.Contains(text, want) {
			t.Errorf("output %q lacks %q", text, want)
		}
	}
}

// A sink that is behind is not wrong: by default only the records up to the group's committed
// offsets are recomputed.
func TestVerifyStopsAtTheGroupsCommittedOffsets(t *testing.T) {
	pool := vsTestDB(t)
	spec, err := LoadSpec("payments")
	if err != nil {
		t.Fatal(err)
	}
	c := consumetest.New(t, map[string]int32{spec.Topic: 1})
	reg := vsSchemas{204: vsSchemaFile(t, "payments.v1-value", 4)}
	landed := vsPayment("P-40311", avropayments.PaymentStatusAuthorised, 0)
	behind := vsPayment("P-40312", avropayments.PaymentStatusAuthorised, 1)
	vsProduce(t, c, spec.Topic, 0, landed.OccurredAt, landed.OrderID, vsEncode(t, reg, 204, landed))
	vsProduce(t, c, spec.Topic, 0, behind.OccurredAt, behind.OrderID, vsEncode(t, reg, 204, behind))
	c.Seed(t, spec.Group, spec.Topic, map[int32]int64{0: 1}, "")
	vsLandPayment(t, pool, landed)
	var out strings.Builder
	res, err := Verify(context.Background(), spec, pool, &Env{Writers: codec.NewWriters(reg)}, Options{}, &out)
	if err != nil {
		t.Fatal(err)
	}
	if !res.OK() || res.Records != 1 || res.Matched != 1 {
		t.Fatalf("result %+v: %s", res, out.String())
	}
	// A group with no committed offsets has landed nothing yet: nothing is expected.
	c.DeleteGroup(t, spec.Group)
	res, err = Verify(context.Background(), spec, pool, &Env{Writers: codec.NewWriters(reg)}, Options{}, &out)
	if err != nil {
		t.Fatal(err)
	}
	if res.Records != 0 || res.Expected != 0 {
		t.Fatalf("without committed offsets: %+v", res)
	}
}

// --from and --to bound the range by broker time instead.
func TestVerifyBetweenBrokerTimes(t *testing.T) {
	pool := vsTestDB(t)
	spec, err := LoadSpec("payments")
	if err != nil {
		t.Fatal(err)
	}
	c := consumetest.New(t, map[string]int32{spec.Topic: 1})
	reg := vsSchemas{204: vsSchemaFile(t, "payments.v1-value", 4)}
	var ps []avropayments.Payment
	for i, id := range []string{"P-40321", "P-40322", "P-40323", "P-40324"} {
		p := vsPayment(id, avropayments.PaymentStatusAuthorised, 10*i)
		ps = append(ps, p)
		vsProduce(t, c, spec.Topic, 0, p.OccurredAt, p.OrderID, vsEncode(t, reg, 204, p))
	}
	vsLandPayment(t, pool, ps[1])
	vsLandPayment(t, pool, ps[2])
	var out strings.Builder
	res, err := Verify(context.Background(), spec, pool, &Env{Writers: codec.NewWriters(reg)},
		Options{From: vsNoon.Add(5 * time.Minute), To: vsNoon.Add(25 * time.Minute)}, &out)
	if err != nil {
		t.Fatal(err)
	}
	if !res.OK() || res.Records != 2 || res.Matched != 2 {
		t.Fatalf("result %+v: %s", res, out.String())
	}
}

// The orders spec recomputes rows through the sink's own mapping and validation: an order the
// sink dead-letters as invalid is not expected in the table.
func TestVerifyOrders(t *testing.T) {
	pool := vsTestDB(t)
	spec, err := LoadSpec("orders")
	if err != nil {
		t.Fatal(err)
	}
	dir, err := stores.Load(context.Background(), pool)
	if err != nil {
		t.Fatal(err)
	}
	c := consumetest.New(t, map[string]int32{spec.Topic: 3})
	reg := vsSchemas{224: vsSchemaFile(t, "orders.v2-value", 4)}
	mk := func(id, store, cur string, total int64) avroorders.Order {
		return avroorders.Order{OrderID: id, StoreID: store, OccurredAt: vsNoon, Currency: cur, TotalMinor: total,
			Lines:      []avroorders.OrderLine{{SKU: "SKU-1", Qty: 1, UnitPriceMinor: total, LineTotalMinor: total}},
			Fulfilment: avroorders.FulfilmentChannelStorePickup, DeliverySpeed: avroorders.DeliverySpeedStandard}
	}
	list := []avroorders.Order{
		mk("O-40331", "207", "EUR", 1200),
		mk("O-40332", "212", "GBP", 800),
		mk("O-40333", "919", "EUR", 500), // unknown store: dead-lettered, never landed
		mk("O-40334", "207", "EUR", 300),
	}
	for i, o := range list {
		vsProduce(t, c, spec.Topic, int32(i%3), vsNoon, o.StoreID, vsEncode(t, reg, 224, o))
	}
	c.Seed(t, spec.Group, spec.Topic, map[int32]int64{0: 2, 1: 1, 2: 1}, "")
	for i, o := range []avroorders.Order{list[0], list[1], list[3]} {
		row := orders.FromDecoded(codec.DecodedOrder{Order: o, Meta: codec.Meta{WriterID: 224}}, int32(i), 0)
		if err := orders.Upsert(context.Background(), pool, row); err != nil {
			t.Fatal(err)
		}
	}
	env := &Env{Writers: codec.NewWriters(reg), Dir: dir}
	var out strings.Builder
	res, err := Verify(context.Background(), spec, pool, env, Options{}, &out)
	if err != nil {
		t.Fatal(err)
	}
	if !res.OK() || res.Expected != 3 || res.Records != 4 {
		t.Fatalf("result %+v: %s", res, out.String())
	}
	// A cancelled row the topic does not cancel differs.
	if err := orders.Cancel(context.Background(), pool, "O-40334", vsNoon.Add(time.Hour)); err != nil {
		t.Fatal(err)
	}
	res, err = Verify(context.Background(), spec, pool, env, Options{}, &out)
	if err != nil {
		t.Fatal(err)
	}
	if len(res.Differ) != 1 || !strings.HasPrefix(res.Differ[0], "O-40334 (status: table cancelled, topic placed") {
		t.Fatalf("differ %v", res.Differ)
	}
}
