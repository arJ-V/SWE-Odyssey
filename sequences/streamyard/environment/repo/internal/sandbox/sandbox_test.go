package sandbox

// Sandboxes (ADR 0006): their names, which topics and groups count as namespaced (and so are
// never copied into a new sandbox or listed as production's), and the copy itself on an
// in-memory cluster: every production topic copied record for record, at the same offsets, with
// its keys, headers, timestamps and own configs, and every production group's committed offsets
// copied to the sandbox's group. Creating the database needs Postgres and is not tested here.

import (
	"context"
	"io"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/topics"
)

func TestSandboxNames(t *testing.T) {
	for n, want := range map[int][2]string{1: {"sbx1", "sy_sbx_1"}, 2: {"sbx2", "sy_sbx_2"}, 14: {"sbx14", "sy_sbx_14"}} {
		s := of(n)
		if s.Number != n || s.Name != want[0] || s.Database != want[1] {
			t.Errorf("sandbox %d: %+v", n, s)
		}
		if !sbxDatabase.MatchString(s.Database) {
			t.Errorf("%s is not recognised as a sandbox database", s.Database)
		}
		if !sbxPrefix.MatchString(s.Name + ".orders.v2") {
			t.Errorf("%s.orders.v2 is not recognised as a sandbox topic", s.Name)
		}
	}
	for _, db := range []string{"streamyard_production", "sy", "sy_sbx_", "sy_sbx_1_old", "x_sy_sbx_1"} {
		if sbxDatabase.MatchString(db) {
			t.Errorf("%s taken for a sandbox database", db)
		}
	}
}

// The line create prints is what the runbook tells people to paste; Apply does the same for
// this process (deploy --rehearse uses it).
func TestEnvAndApply(t *testing.T) {
	s := of(2)
	if got := s.Env(); got != "export SY_NAMESPACE=sbx2 PGDATABASE=sy_sbx_2" {
		t.Fatalf("Env() = %q", got)
	}
	t.Setenv("SY_NAMESPACE", "")
	t.Setenv("PGDATABASE", "streamyard")
	s.Apply()
	if os.Getenv("SY_NAMESPACE") != "sbx2" || os.Getenv("PGDATABASE") != "sy_sbx_2" {
		t.Fatalf("after Apply: SY_NAMESPACE=%s PGDATABASE=%s", os.Getenv("SY_NAMESPACE"), os.Getenv("PGDATABASE"))
	}
	if topics.Topic("orders.v2") != "sbx2.orders.v2" || topics.Group("orders-sink") != "sbx2.orders-sink" {
		t.Fatalf("names after Apply: %s %s", topics.Topic("orders.v2"), topics.Group("orders-sink"))
	}
}

func TestIsNamespaced(t *testing.T) {
	for _, name := range []string{"sbx1.orders.v2", "sbx12.dlq.orders-sink", "ns-preview.orders.v2", "ns-a1-b2.refunds-sink",
		"g0123456789ab.payments.v1", "gdeadbeef0042.refunds-sink"} {
		if !IsNamespaced(name) {
			t.Errorf("%s is namespaced", name)
		}
	}
	for _, name := range []string{"orders.v2", "dlq.orders-sink", "orders-sink", "sbx.orders.v2", "sbxA.orders.v2",
		"ns-.orders.v2", "ns-Upper.orders", "g0123.orders.v2", "g0123456789abc.orders", "_schemas", "payments.v1"} {
		if IsNamespaced(name) {
			t.Errorf("%s is not namespaced", name)
		}
	}
}

// Every namespace a sandbox gets is recognised as one: a later sandbox must not copy an earlier
// sandbox's topics as if they were production's.
func TestASandboxsNamesAreNamespaced(t *testing.T) {
	for n := 1; n <= 20; n++ {
		t.Setenv("SY_NAMESPACE", of(n).Name)
		for _, name := range []string{topics.Topic("orders.v2"), topics.Group("orders-sink"), topics.DLQ("orders-sink")} {
			if !IsNamespaced(name) {
				t.Errorf("%s is not seen as namespaced", name)
			}
		}
	}
}

type copyTest struct {
	c   *consumetest.Cluster
	cl  *clients
	adm *kadm.Client
}

func newCopyTest(t *testing.T) *copyTest {
	c := consumetest.New(t, nil)
	cl := c.Client(t, kgo.RecordPartitioner(kgo.ManualPartitioner()), kgo.ProducerLinger(0))
	adm := kadm.NewClient(cl)
	return &copyTest{c: c, cl: &clients{cl: cl, adm: adm}, adm: adm}
}

func TestCopyTopicsCopiesEveryRecordAtItsOffset(t *testing.T) {
	ct := newCopyTest(t)
	c := ct.c
	c.CreateTopic(t, "orders.v2", 3, map[string]string{"retention.ms": "-1"})
	c.CreateTopic(t, "refunds.v1", 2, nil)
	c.CreateTopic(t, "dlq.orders-sink", 1, nil)
	c.CreateTopic(t, "sbx1.orders.v2", 3, nil) // an earlier sandbox's: not copied
	at := time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)
	cl := c.Client(t, kgo.RecordPartitioner(kgo.ManualPartitioner()))
	for i := 0; i < 7; i++ {
		rec := &kgo.Record{Topic: "orders.v2", Partition: int32(i % 3), Key: []byte("207"), Value: []byte{0, 0, 0, 0, 9, byte(i)},
			Timestamp: at.Add(time.Duration(i) * time.Minute), Headers: []kgo.RecordHeader{{Key: "trace", Value: []byte{byte('a' + i)}}}}
		if err := cl.ProduceSync(context.Background(), rec).FirstErr(); err != nil {
			t.Fatal(err)
		}
	}
	c.Produce(t, "dlq.orders-sink", 0, []byte("207"), []byte("letter"), kgo.RecordHeader{Key: "sy-reason", Value: []byte("invalid")})
	c.Produce(t, "sbx1.orders.v2", 0, []byte("207"), []byte("sandbox record"))
	c.Produce(t, "refunds.v1", 1, []byte("O-40501"), nil) // a tombstone is a record too

	var out strings.Builder
	if err := ct.cl.copyTopics(context.Background(), of(2), &out); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(out.String(), "sandbox sbx2: 3 topics, 9 records copied") {
		t.Errorf("output %q", out.String())
	}
	live, err := ct.adm.ListTopics(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	for name, parts := range map[string]int{"sbx2.orders.v2": 3, "sbx2.refunds.v1": 2, "sbx2.dlq.orders-sink": 1} {
		if !live.Has(name) || len(live[name].Partitions) != parts {
			t.Errorf("%s: %+v", name, live[name])
		}
	}
	if live.Has("sbx2.sbx1.orders.v2") {
		t.Error("an earlier sandbox's topic was copied")
	}
	if got := c.TopicConfig(t, "sbx2.orders.v2", "retention.ms"); got != "-1" {
		t.Errorf("the copy's retention.ms is %q, want the topic's own -1", got)
	}
	for p := int32(0); p < 3; p++ {
		src, dst := c.Records(t, "orders.v2", p), c.Records(t, "sbx2.orders.v2", p)
		if len(src) != len(dst) {
			t.Fatalf("partition %d: %d records, copy has %d", p, len(src), len(dst))
		}
		for i := range src {
			a, b := src[i], dst[i]
			if a.Offset != b.Offset || string(a.Key) != string(b.Key) || string(a.Value) != string(b.Value) ||
				!a.Timestamp.Equal(b.Timestamp) || len(b.Headers) != 1 || string(a.Headers[0].Value) != string(b.Headers[0].Value) {
				t.Errorf("partition %d record %d: %+v copied as %+v", p, i, a, b)
			}
		}
	}
	tomb := c.Records(t, "sbx2.refunds.v1", 1)
	if len(tomb) != 1 || tomb[0].Value != nil {
		t.Errorf("the tombstone was copied as %+v", tomb)
	}
}

func TestCopyGroupsCopiesCommittedOffsets(t *testing.T) {
	ct := newCopyTest(t)
	c := ct.c
	c.CreateTopic(t, "orders.v2", 2, nil)
	c.CreateTopic(t, "payments.v1", 1, nil)
	c.CreateTopic(t, "sbx1.orders.v2", 1, nil)
	c.ProduceN(t, "orders.v2", 0, 4, consumetest.Values("o"))
	c.ProduceN(t, "orders.v2", 1, 2, consumetest.Values("o"))
	c.ProduceN(t, "payments.v1", 0, 3, consumetest.Values("p"))
	c.Seed(t, "orders-sink", "orders.v2", map[int32]int64{0: 3, 1: 2}, "0931_rewind")
	c.Seed(t, "payments-sink", "payments.v1", map[int32]int64{0: 1}, "")
	c.Seed(t, "sbx1.orders-sink", "sbx1.orders.v2", map[int32]int64{0: 1}, "") // an earlier sandbox's group
	// As Create does: the topics first, so the copied offsets have partitions to point at.
	if err := ct.cl.copyTopics(context.Background(), of(2), io.Discard); err != nil {
		t.Fatal(err)
	}
	if err := ct.cl.copyGroups(context.Background(), of(2), io.Discard); err != nil {
		t.Fatal(err)
	}
	if got := c.Committed(t, "sbx2.orders-sink", "sbx2.orders.v2"); got[0] != 3 || got[1] != 2 {
		t.Errorf("sbx2.orders-sink: %v", got)
	}
	if meta := c.CommittedMetadata(t, "sbx2.orders-sink", "sbx2.orders.v2"); meta[0] != "0931_rewind" {
		t.Errorf("metadata %v, want the production group's", meta)
	}
	if got := c.Committed(t, "sbx2.payments-sink", "sbx2.payments.v1"); got[0] != 1 {
		t.Errorf("sbx2.payments-sink: %v", got)
	}
	groups, err := ct.adm.ListGroups(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	for _, g := range groups.Groups() {
		if strings.HasPrefix(g, "sbx2.sbx1.") {
			t.Errorf("an earlier sandbox's group was copied: %s", g)
		}
	}
}
