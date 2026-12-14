//go:build integration

package audit_test

// sy-audit's index against a real Postgres (go test -tags integration, libpq's environment
// pointing at a database the test may create a schema in). Letters are written as the services
// write them (dlq.Writer on an in-memory cluster) or, for envelope v1, as the services wrote them
// before 2026-09, and read back from the cluster before they are indexed.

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
	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/internal/audit"
	"streamyard/internal/deploy"
	"streamyard/internal/ops"
	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/dlq"
	"streamyard/pkg/topics"
)

// newTestDB returns a pool on a fresh schema built by the repository's migrations.
func newTestDB(t *testing.T) *pgxpool.Pool {
	t.Helper()
	if os.Getenv("PGHOST") == "" && os.Getenv("PGDATABASE") == "" {
		t.Skip("no Postgres: set PGHOST/PGDATABASE (libpq environment) to run the integration tests")
	}
	ctx := context.Background()
	schema := fmt.Sprintf("sy_audit_test_%d_%d", os.Getpid(), rand.Intn(1_000_000))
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
	return pool
}

const (
	ordersGroup   = "orders-sink"
	paymentsGroup = "payments-sink"
)

// v1Letter is a letter as the services wrote them before envelope v2: x-origin-* headers, no
// reason (every v1 letter was an invalid record) and the broker's timestamp as its time.
func v1Letter(c *consumetest.Cluster, t *testing.T, group string, origin string, partition int32, offset int64, at time.Time, errText string) {
	t.Helper()
	cl := c.Client(t)
	rec := &kgo.Record{Topic: topics.DLQ(group), Key: []byte("O-40311"), Value: []byte("payload"), Timestamp: at,
		Headers: []kgo.RecordHeader{
			{Key: "x-origin-topic", Value: []byte(origin)},
			{Key: "x-origin-partition", Value: []byte(fmt.Sprint(partition))},
			{Key: "x-origin-offset", Value: []byte(fmt.Sprint(offset))},
			{Key: "x-error", Value: []byte(errText)},
			{Key: "x-consumer", Value: []byte("sy-payments")},
		}}
	if err := cl.ProduceSync(context.Background(), rec).FirstErr(); err != nil {
		t.Fatal(err)
	}
}

// sendLetter dead-letters a record of an origin topic through the group's writer.
func sendLetter(t *testing.T, w *dlq.Writer, origin string, partition int32, offset int64, reason string, cause error) {
	t.Helper()
	rec := &kgo.Record{Topic: topics.Topic(origin), Partition: partition, Offset: offset, Key: []byte("207"), Value: []byte{0, 0, 0, 0, 7, 1, 2}}
	if err := w.Send(context.Background(), rec, reason, cause); err != nil {
		t.Fatal(err)
	}
}

func indexAll(t *testing.T, c *consumetest.Cluster, ix *audit.Indexer, group string) int {
	t.Helper()
	recs := c.Records(t, topics.DLQ(group), 0)
	for _, r := range recs {
		if err := ix.Handle(context.Background(), r); err != nil {
			t.Fatalf("%s@%d: %v", r.Topic, r.Offset, err)
		}
	}
	return len(recs)
}

func letters(t *testing.T, pool *pgxpool.Pool, group, reason string, limit int) []audit.Letter {
	t.Helper()
	got, err := audit.List(context.Background(), pool, group, reason, limit)
	if err != nil {
		t.Fatal(err)
	}
	return got
}

func TestIndexingAV2Letter(t *testing.T) {
	pool := newTestDB(t)
	c := consumetest.New(t, map[string]int32{"orders.v2": 6})
	w := c.DLQ(t, ordersGroup, "sy-orders")
	sendLetter(t, w, "orders.v2", 4, 120331, dlq.ReasonInvalid, errors.New(`invalid order: unknown store "919"`))
	indexAll(t, c, &audit.Indexer{Pool: pool}, ordersGroup)
	got := letters(t, pool, "", "", 10)
	if len(got) != 1 {
		t.Fatalf("%d rows", len(got))
	}
	l := got[0]
	if l.DLQTopic != "dlq.orders-sink" || l.DLQPartition != 0 || l.DLQOffset != 0 || l.Envelope != 2 {
		t.Errorf("position %s/%d@%d envelope %d", l.DLQTopic, l.DLQPartition, l.DLQOffset, l.Envelope)
	}
	if l.OriginTopic == nil || *l.OriginTopic != "orders.v2" || *l.OriginPartition != 4 || *l.OriginOffset != 120331 {
		t.Errorf("origin %v/%v@%v", l.OriginTopic, l.OriginPartition, l.OriginOffset)
	}
	if l.Reason == nil || *l.Reason != "invalid" || l.Consumer == nil || *l.Consumer != "sy-orders" {
		t.Errorf("reason %v consumer %v", l.Reason, l.Consumer)
	}
	if l.Error == nil || !strings.Contains(*l.Error, `unknown store "919"`) {
		t.Errorf("error %v", l.Error)
	}
	if l.DeadAt == nil || time.Since(*l.DeadAt) > time.Minute {
		t.Errorf("dead_at %v, want the writer's time", l.DeadAt)
	}
}

func TestIndexingAV1Letter(t *testing.T) {
	pool := newTestDB(t)
	c := consumetest.New(t, map[string]int32{topics.DLQ(paymentsGroup): 1})
	at := time.Date(2026, 8, 14, 9, 30, 0, 0, time.UTC)
	v1Letter(c, t, paymentsGroup, "payments.v1", 2, 7781, at, "payment P-40311: amount 0")
	indexAll(t, c, &audit.Indexer{Pool: pool}, paymentsGroup)
	got := letters(t, pool, paymentsGroup, "", 10)
	if len(got) != 1 {
		t.Fatalf("%d rows", len(got))
	}
	l := got[0]
	if l.Envelope != 1 {
		t.Errorf("envelope %d, want 1", l.Envelope)
	}
	if *l.Reason != "invalid" || *l.Consumer != "sy-payments" || *l.Error != "payment P-40311: amount 0" {
		t.Errorf("reason %s consumer %s error %s", *l.Reason, *l.Consumer, *l.Error)
	}
	if *l.OriginTopic != "payments.v1" || *l.OriginPartition != 2 || *l.OriginOffset != 7781 {
		t.Errorf("origin %s/%d@%d", *l.OriginTopic, *l.OriginPartition, *l.OriginOffset)
	}
	if l.DeadAt == nil || !l.DeadAt.Equal(at) {
		t.Errorf("dead_at %v, want the broker time %s", l.DeadAt, at)
	}
}

func TestIndexingIsIdempotentByTheLettersPosition(t *testing.T) {
	pool := newTestDB(t)
	c := consumetest.New(t, map[string]int32{"payments.v1": 6})
	w := c.DLQ(t, paymentsGroup, "sy-payments")
	for i := int64(0); i < 3; i++ {
		sendLetter(t, w, "payments.v1", 1, 500+i, dlq.ReasonInvalid, errors.New("payment without ids"))
	}
	ix := &audit.Indexer{Pool: pool}
	for i := 0; i < 3; i++ {
		indexAll(t, c, ix, paymentsGroup)
	}
	if got := letters(t, pool, paymentsGroup, "", 100); len(got) != 3 {
		t.Fatalf("%d rows after indexing three letters three times, want 3", len(got))
	}
}

// In a sandbox the letter's topic is sbxN.dlq.<group>; the index keeps logical names, so the
// API and the dashboards query a sandbox's index as they query production's.
func TestIndexingInANamespaceKeepsLogicalNames(t *testing.T) {
	pool := newTestDB(t)
	c := consumetest.New(t, nil)
	t.Setenv("SY_NAMESPACE", "sbx2")
	c.CreateTopic(t, topics.Topic("orders.v2"), 6, nil)
	w := c.DLQ(t, ordersGroup, "sy-orders")
	sendLetter(t, w, "orders.v2", 0, 11, dlq.ReasonUndecodable, errors.New("decode: body: short buffer"))
	recs := c.Records(t, "sbx2.dlq.orders-sink", 0)
	if len(recs) != 1 {
		t.Fatalf("%d letters on sbx2.dlq.orders-sink", len(recs))
	}
	if err := (&audit.Indexer{Pool: pool}).Handle(context.Background(), recs[0]); err != nil {
		t.Fatal(err)
	}
	got := letters(t, pool, ordersGroup, "", 10)
	if len(got) != 1 || got[0].DLQTopic != "dlq.orders-sink" || *got[0].OriginTopic != "orders.v2" {
		t.Fatalf("rows %+v", got)
	}
}

func TestListFiltersAndOrders(t *testing.T) {
	pool := newTestDB(t)
	c := consumetest.New(t, map[string]int32{"orders.v2": 6, "payments.v1": 6})
	orders := c.DLQ(t, ordersGroup, "sy-orders")
	payments := c.DLQ(t, paymentsGroup, "sy-payments")
	sendLetter(t, orders, "orders.v2", 0, 1, dlq.ReasonInvalid, errors.New("invalid order: no lines"))
	sendLetter(t, orders, "orders.v2", 1, 2, dlq.ReasonUndecodable, errors.New("decode: body: short buffer"))
	sendLetter(t, payments, "payments.v1", 3, 3, dlq.ReasonInvalid, errors.New("payment P-40401: amount 0"))
	v1Letter(c, t, paymentsGroup, "payments.v1", 4, 4, time.Date(2026, 8, 1, 0, 0, 0, 0, time.UTC), "payment without ids")
	ix := &audit.Indexer{Pool: pool}
	indexAll(t, c, ix, ordersGroup)
	indexAll(t, c, ix, paymentsGroup)

	all := letters(t, pool, "", "", 100)
	if len(all) != 4 {
		t.Fatalf("%d letters, want 4", len(all))
	}
	for i := 1; i < len(all); i++ {
		if all[i-1].DeadAt.Before(*all[i].DeadAt) {
			t.Fatalf("not newest first: %v before %v", all[i-1].DeadAt, all[i].DeadAt)
		}
	}
	if last := all[3]; last.Envelope != 1 {
		t.Errorf("the oldest letter (v1, August) should be last: %+v", last)
	}
	if got := letters(t, pool, ordersGroup, "", 100); len(got) != 2 {
		t.Errorf("orders-sink: %d letters, want 2", len(got))
	}
	if got := letters(t, pool, "", "invalid", 100); len(got) != 3 {
		t.Errorf("invalid: %d letters, want 3 (v1 letters are invalid)", len(got))
	}
	if got := letters(t, pool, ordersGroup, "undecodable", 100); len(got) != 1 || *got[0].OriginOffset != 2 {
		t.Errorf("orders-sink undecodable: %+v", got)
	}
	if got := letters(t, pool, "", "", 2); len(got) != 2 {
		t.Errorf("limit 2: %d letters", len(got))
	}
	if got := letters(t, pool, "no-such-group", "", 100); len(got) != 0 {
		t.Errorf("an unknown group: %+v", got)
	}
}

// A letter whose time cannot be read is indexed without one and listed after the others.
func TestALetterWithoutATimeIsListedLast(t *testing.T) {
	pool := newTestDB(t)
	c := consumetest.New(t, map[string]int32{"orders.v2": 6})
	w := c.DLQ(t, ordersGroup, "sy-orders")
	sendLetter(t, w, "orders.v2", 0, 1, dlq.ReasonInvalid, errors.New("invalid order: no lines"))
	cl := c.Client(t)
	odd := &kgo.Record{Topic: topics.DLQ(ordersGroup), Headers: []kgo.RecordHeader{
		{Key: dlq.HeaderOriginTopic, Value: []byte("orders.v2")}, {Key: dlq.HeaderOriginPartition, Value: []byte("0")},
		{Key: dlq.HeaderOriginOffset, Value: []byte("2")}, {Key: dlq.HeaderReason, Value: []byte("invalid")},
		{Key: dlq.HeaderDeadAt, Value: []byte("yesterday")},
	}}
	if err := cl.ProduceSync(context.Background(), odd).FirstErr(); err != nil {
		t.Fatal(err)
	}
	indexAll(t, c, &audit.Indexer{Pool: pool}, ordersGroup)
	got := letters(t, pool, ordersGroup, "", 10)
	if len(got) != 2 || got[0].DeadAt == nil || got[1].DeadAt != nil || *got[1].OriginOffset != 2 {
		t.Fatalf("rows %+v", got)
	}
}

// reindex-dead-letters (internal/ops) reads every registered dead-letter topic from its start
// and indexes what sy-audit has not: the repair after an index was lost or a topic registered late.
func TestReindexDeadLetters(t *testing.T) {
	pool := newTestDB(t)
	c := consumetest.New(t, map[string]int32{"orders.v2": 6, "payments.v1": 6})
	orders := c.DLQ(t, ordersGroup, "sy-orders")
	payments := c.DLQ(t, paymentsGroup, "sy-payments")
	for i := int64(0); i < 4; i++ {
		sendLetter(t, orders, "orders.v2", int32(i), 900+i, dlq.ReasonInvalid, errors.New("invalid order: no lines"))
	}
	sendLetter(t, payments, "payments.v1", 0, 77, dlq.ReasonInvalid, errors.New("payment P-40501: amount 0"))
	// sy-audit had indexed the first orders letter only.
	first := c.Records(t, topics.DLQ(ordersGroup), 0)[0]
	if err := (&audit.Indexer{Pool: pool}).Handle(context.Background(), first); err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "deploy"), 0o755); err != nil {
		t.Fatal(err)
	}
	registry := "topics:\n  - group: " + ordersGroup + "\n  - group: " + paymentsGroup + "\n"
	if err := os.WriteFile(filepath.Join(root, dlq.RegistryPath), []byte(registry), 0o644); err != nil {
		t.Fatal(err)
	}
	var out strings.Builder
	env := &ops.Env{Root: root, Out: &out, Pool: pool, Admin: kadm.NewClient(c.Client(t))}
	if err := ops.Run(context.Background(), env, "reindex-dead-letters", nil); err != nil {
		t.Fatal(err)
	}
	if got := letters(t, pool, "", "", 100); len(got) != 5 {
		t.Fatalf("%d letters indexed, want 5", len(got))
	}
	for _, want := range []string{"dlq.orders-sink: 4 letters", "dlq.payments-sink: 1 letters"} {
		if !strings.Contains(out.String(), want) {
			t.Errorf("output %q, want %q", out.String(), want)
		}
	}
	if err := ops.Run(context.Background(), env, "reindex-dead-letters", nil); err != nil {
		t.Fatal(err)
	}
	if got := letters(t, pool, "", "", 100); len(got) != 5 {
		t.Fatalf("%d letters after a second run, want 5", len(got))
	}
}
