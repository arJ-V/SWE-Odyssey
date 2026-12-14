//go:build integration

package consume_test

// TxSink against a real Postgres (ADR 0002, "Sinks that are not idempotent"). Run with
//
//	go test -tags integration ./pkg/consume/
//
// and libpq's environment pointing at a database the test may create a schema in (PGHOST,
// PGUSER, PGPASSWORD, PGDATABASE): a sandbox's database, or a throwaway Postgres. Each test
// creates its own schema with sink_offsets as db/migrations creates it, and drops it after.
// The Kafka side is kfake, as in the other tests of this package.

import (
	"context"
	"fmt"
	"math/rand"
	"os"
	"path/filepath"
	"strconv"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume"
	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/dlq"
	"streamyard/pkg/topics"
)

// sinkOffsetsDDL is the migration that creates sink_offsets, read from the repository so the
// test follows the table as it is.
func sinkOffsetsDDL(t *testing.T) string {
	t.Helper()
	matches, err := filepath.Glob("../../db/migrations/*_sink_offsets.sql")
	if err != nil || len(matches) != 1 {
		t.Fatalf("finding the sink_offsets migration: %v %v", matches, err)
	}
	data, err := os.ReadFile(matches[0])
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

// testDB returns a pool whose search path is a fresh schema holding sink_offsets and a
// running-totals table (the kind of non-idempotent write TxSink exists for).
func testDB(t *testing.T) *pgxpool.Pool {
	t.Helper()
	if os.Getenv("PGHOST") == "" && os.Getenv("PGDATABASE") == "" {
		t.Skip("no Postgres: set PGHOST/PGDATABASE (libpq environment) to run TxSink's integration tests")
	}
	ctx := context.Background()
	schema := fmt.Sprintf("sy_txsink_test_%d_%d", os.Getpid(), rand.Intn(1_000_000))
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
	for _, stmt := range []string{
		sinkOffsetsDDL(t),
		`CREATE TABLE store_totals (store_id text PRIMARY KEY, total_minor bigint NOT NULL, records integer NOT NULL)`,
	} {
		if _, err := pool.Exec(ctx, stmt); err != nil {
			t.Fatalf("%s: %v", stmt, err)
		}
	}
	return pool
}

// addSale is a TxHandler that adds a record's amount to its store's running total: run twice
// for one record, it counts twice. The key is the store, the value the amount in minor units.
func addSale(ctx context.Context, tx pgx.Tx, r *kgo.Record) error {
	amount, err := strconv.ParseInt(string(r.Value), 10, 64)
	if err != nil {
		return consume.Permanent(dlq.ReasonInvalid, err)
	}
	_, err = tx.Exec(ctx, `INSERT INTO store_totals (store_id, total_minor, records) VALUES ($1, $2, 1)
ON CONFLICT (store_id) DO UPDATE SET total_minor = store_totals.total_minor + EXCLUDED.total_minor,
  records = store_totals.records + 1`, string(r.Key), amount)
	return err
}

func totals(t *testing.T, pool *pgxpool.Pool) map[string][2]int64 {
	t.Helper()
	rows, err := pool.Query(context.Background(), `SELECT store_id, total_minor, records FROM store_totals`)
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	out := map[string][2]int64{}
	for rows.Next() {
		var id string
		var total, n int64
		if err := rows.Scan(&id, &total, &n); err != nil {
			t.Fatal(err)
		}
		out[id] = [2]int64{total, n}
	}
	return out
}

func waitSinkOffsets(t *testing.T, pool *pgxpool.Pool, group, topic string, want map[int32]int64) {
	t.Helper()
	deadline := time.Now().Add(wait)
	for {
		ok := true
		got := map[int32]int64{}
		for p, w := range want {
			next, has, err := consume.SinkOffset(context.Background(), pool, group, topic, p)
			if err != nil {
				t.Fatal(err)
			}
			got[p] = next
			if !has || next < w {
				ok = false
			}
		}
		if ok {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("sink_offsets of %s on %s: %v, want %v", group, topic, got, want)
		}
		time.Sleep(20 * time.Millisecond)
	}
}

// sales writes amounts for stores 201 and 207 to two partitions: partition 0 gets store 201's
// 10 sales of 100..1000, partition 1 store 207's 10 sales of 5 each.
func sales(t *testing.T, c *consumetest.Cluster, topic string) {
	t.Helper()
	c.ProduceN(t, topic, 0, 10, func(i int) ([]byte, []byte) { return []byte("201"), []byte(strconv.Itoa((i + 1) * 100)) })
	c.ProduceN(t, topic, 1, 10, func(i int) ([]byte, []byte) { return []byte("207"), []byte("5") })
}

func runTx(c *consumetest.Cluster, t *testing.T, cfg consume.Config, pool *pgxpool.Pool, h consume.TxHandler) func() {
	return c.StartFunc(t, func(ctx context.Context) error { return consume.RunTx(ctx, c.Fast(cfg), pool, h) })
}

func TestSinkOffsetRoundTrip(t *testing.T) {
	pool := testDB(t)
	ctx := context.Background()
	if _, ok, err := consume.SinkOffset(ctx, pool, "daily-sink", "orders.v2", 3); err != nil || ok {
		t.Fatalf("SinkOffset of a partition with no row = ok %v, err %v; want not found", ok, err)
	}
	for _, next := range []int64{17, 4200} {
		tx, err := pool.Begin(ctx)
		if err != nil {
			t.Fatal(err)
		}
		if err := consume.SetSinkOffset(ctx, tx, "daily-sink", "orders.v2", 3, next); err != nil {
			t.Fatal(err)
		}
		if err := tx.Commit(ctx); err != nil {
			t.Fatal(err)
		}
		got, ok, err := consume.SinkOffset(ctx, pool, "daily-sink", "orders.v2", 3)
		if err != nil || !ok || got != next {
			t.Fatalf("SinkOffset after SetSinkOffset(%d) = %d, %v, %v", next, got, ok, err)
		}
	}
	// A rolled-back write leaves the row as it was.
	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if err := consume.SetSinkOffset(ctx, tx, "daily-sink", "orders.v2", 3, 9999); err != nil {
		t.Fatal(err)
	}
	_ = tx.Rollback(ctx)
	if got, _, _ := consume.SinkOffset(ctx, pool, "daily-sink", "orders.v2", 3); got != 4200 {
		t.Errorf("after a rollback SinkOffset = %d, want 4200", got)
	}
	// Rows are per group, topic and partition.
	if _, ok, _ := consume.SinkOffset(ctx, pool, "other-sink", "orders.v2", 3); ok {
		t.Error("another group sees daily-sink's row")
	}
}

func TestRunTxWritesRowsAndOffsetsTogether(t *testing.T) {
	pool := testDB(t)
	c := consumetest.New(t, map[string]int32{"orders.v2": 2})
	sales(t, c, "orders.v2")
	cfg := cfgFor("totals-sink", "orders.v2")
	stop := runTx(c, t, cfg, pool, addSale)
	waitSinkOffsets(t, pool, "totals-sink", "orders.v2", map[int32]int64{0: 10, 1: 10})
	// Kafka offsets are committed as well, for lag tools.
	c.WaitCommitted(t, "totals-sink", "orders.v2", map[int32]int64{0: 10, 1: 10}, wait)
	stop()
	got := totals(t, pool)
	if got["201"] != [2]int64{5500, 10} || got["207"] != [2]int64{50, 10} {
		t.Errorf("totals %v, want 201: 5500 over 10, 207: 50 over 10", got)
	}
}

func TestRunTxRestartsAtSinkOffsetsNotAtKafkaOffsets(t *testing.T) {
	pool := testDB(t)
	c := consumetest.New(t, map[string]int32{"orders.v2": 2})
	sales(t, c, "orders.v2")
	cfg := cfgFor("totals-sink", "orders.v2")
	stop := runTx(c, t, cfg, pool, addSale)
	waitSinkOffsets(t, pool, "totals-sink", "orders.v2", map[int32]int64{0: 10, 1: 10})
	c.WaitCommitted(t, "totals-sink", "orders.v2", map[int32]int64{0: 10, 1: 10}, wait)
	stop()

	// The group's Kafka offsets are moved back (a stale commit, a seek by hand): the sink's own
	// offsets win, and nothing is added twice.
	c.Seed(t, "totals-sink", "orders.v2", map[int32]int64{0: 0, 1: 0}, "rewound")
	c.ProduceN(t, "orders.v2", 0, 1, func(int) ([]byte, []byte) { return []byte("201"), []byte("1") })
	stop = runTx(c, t, cfg, pool, addSale)
	waitSinkOffsets(t, pool, "totals-sink", "orders.v2", map[int32]int64{0: 11})
	stop()
	got := totals(t, pool)
	if got["201"] != [2]int64{5501, 11} || got["207"] != [2]int64{50, 10} {
		t.Errorf("totals after a restart %v, want 201: 5501 over 11, 207: 50 over 10", got)
	}
}

func TestRunTxPartitionWithoutARowStartsAtTheGroupsOffsets(t *testing.T) {
	pool := testDB(t)
	c := consumetest.New(t, map[string]int32{"orders.v2": 2})
	sales(t, c, "orders.v2")
	c.Seed(t, "totals-sink", "orders.v2", map[int32]int64{0: 8, 1: 10}, "seek")
	stop := runTx(c, t, cfgFor("totals-sink", "orders.v2"), pool, addSale)
	waitSinkOffsets(t, pool, "totals-sink", "orders.v2", map[int32]int64{0: 10})
	stop()
	got := totals(t, pool)
	if got["201"] != [2]int64{1900, 2} {
		t.Errorf("store 201 totals %v, want 900+1000 over 2 records (from the group's offset 8)", got["201"])
	}
	if _, ok := got["207"]; ok {
		t.Errorf("store 207 has a total %v although its group offset was at the end", got["207"])
	}
}

func TestRunTxRollsBackTheBatchOnATransientError(t *testing.T) {
	pool := testDB(t)
	c := consumetest.New(t, map[string]int32{"orders.v2": 2})
	sales(t, c, "orders.v2")
	failed := 0
	h := func(ctx context.Context, tx pgx.Tx, r *kgo.Record) error {
		if err := addSale(ctx, tx, r); err != nil {
			return err
		}
		if r.Partition == 0 && r.Offset == 6 && failed < 2 {
			failed++
			return errDown // after its own write: the whole batch must roll back
		}
		return nil
	}
	stop := runTx(c, t, cfgFor("totals-sink", "orders.v2"), pool, h)
	waitSinkOffsets(t, pool, "totals-sink", "orders.v2", map[int32]int64{0: 10, 1: 10})
	stop()
	if failed != 2 {
		t.Fatalf("the failing record failed %d times, want 2", failed)
	}
	if got := totals(t, pool)["201"]; got != [2]int64{5500, 10} {
		t.Errorf("store 201 %v after two rolled-back batches, want 5500 over 10 (each sale once)", got)
	}
}

func TestRunTxDeadLettersAPermanentRecordAndKeepsTheRestOfItsBatch(t *testing.T) {
	pool := testDB(t)
	c := consumetest.New(t, map[string]int32{"orders.v2": 1})
	c.ProduceN(t, "orders.v2", 0, 5, func(i int) ([]byte, []byte) {
		if i == 2 {
			return []byte("209"), []byte("twelve")
		}
		return []byte("209"), []byte("10")
	})
	cfg := cfgFor("totals-sink", "orders.v2")
	cfg.DLQ = c.DLQ(t, cfg.Group, "sy-totals")
	partial := func(ctx context.Context, tx pgx.Tx, r *kgo.Record) error {
		if r.Offset == 2 {
			// A write, then the permanent error: the write is rolled back to the record's savepoint.
			if _, err := tx.Exec(ctx, `INSERT INTO store_totals VALUES ('poison', 1, 1)`); err != nil {
				return err
			}
		}
		return addSale(ctx, tx, r)
	}
	stop := runTx(c, t, cfg, pool, partial)
	waitSinkOffsets(t, pool, "totals-sink", "orders.v2", map[int32]int64{0: 5})
	stop()
	got := totals(t, pool)
	if got["209"] != [2]int64{40, 4} {
		t.Errorf("store 209 %v, want 40 over 4 records", got["209"])
	}
	if _, ok := got["poison"]; ok {
		t.Error("the dead-lettered record's own write was committed")
	}
	letters := c.Letters(t, cfg.Group)
	if len(letters) != 1 || letters[0].OriginOffset != 2 || letters[0].Reason != dlq.ReasonInvalid {
		t.Errorf("letters %+v, want one invalid letter for offset 2", letters)
	}
}

func TestRunTxStopMidBatchLosesAndDoublesNothing(t *testing.T) {
	pool := testDB(t)
	c := consumetest.New(t, map[string]int32{"orders.v2": 1})
	c.ProduceN(t, "orders.v2", 0, 30, func(i int) ([]byte, []byte) { return []byte("212"), []byte("3") })
	gate := consumetest.NewGate()
	h := func(ctx context.Context, tx pgx.Tx, r *kgo.Record) error {
		if r.Offset == 17 {
			if err := gate.Enter(ctx); err != nil {
				return err
			}
		}
		return addSale(ctx, tx, r)
	}
	cfg := cfgFor("totals-sink", "orders.v2")
	stop := runTx(c, t, cfg, pool, h)
	gate.Wait(t, 1, wait)
	stop() // the batch holding offset 17 is rolled back
	next, _, err := consume.SinkOffset(context.Background(), pool, "totals-sink", "orders.v2", 0)
	if err != nil {
		t.Fatal(err)
	}
	mid := totals(t, pool)["212"]
	if mid[1] != next {
		t.Fatalf("after the stop: %d records counted, sink_offsets says %d: rows and offsets disagree", mid[1], next)
	}
	stop = runTx(c, t, cfg, pool, addSale)
	waitSinkOffsets(t, pool, "totals-sink", "orders.v2", map[int32]int64{0: 30})
	stop()
	if got := totals(t, pool)["212"]; got != [2]int64{90, 30} {
		t.Errorf("store 212 %v after a stop and a restart, want 90 over 30", got)
	}
}

func TestRunTxInANamespaceKeysSinkOffsetsByTheNamespacedNames(t *testing.T) {
	pool := testDB(t)
	c := consumetest.New(t, nil)
	t.Setenv("SY_NAMESPACE", "sbx2")
	c.CreateTopic(t, topics.Topic("orders.v2"), 1, nil)
	c.ProduceN(t, topics.Topic("orders.v2"), 0, 3, func(int) ([]byte, []byte) { return []byte("221"), []byte("7") })
	stop := runTx(c, t, cfgFor("totals-sink", "orders.v2"), pool, addSale)
	waitSinkOffsets(t, pool, "sbx2.totals-sink", "sbx2.orders.v2", map[int32]int64{0: 3})
	stop()
	if _, ok, _ := consume.SinkOffset(context.Background(), pool, "totals-sink", "orders.v2", 0); ok {
		t.Error("a sandbox consumer wrote a sink_offsets row under the production names")
	}
}
