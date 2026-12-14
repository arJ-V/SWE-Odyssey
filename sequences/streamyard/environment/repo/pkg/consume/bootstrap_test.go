package consume_test

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"sync"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume"
	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/dlq"
)

// Bootstrap (ADR 0002, "State from compacted topics"): a group with no offsets on a compacted
// topic reads it partition by partition to the watermarks captured at the start, commits them,
// then runs live. These tests use a compacted state topic of their own, prices.state: the shelf
// price of a SKU at a store, keyed "SKU|store", with a tombstone when a store delists a SKU.

var compacted = map[string]string{"cleanup.policy": "compact"}

// stateRec is one record a bootstrap handler saw.
type stateRec struct {
	partition int32
	offset    int64
	key       string
	value     string
	tombstone bool
}

// stateTable is what a sink builds from a compacted topic: the latest value per key.
type stateTable struct {
	mu   sync.Mutex
	rows map[string]string
	seen []stateRec
}

func newStateTable() *stateTable { return &stateTable{rows: map[string]string{}} }

func (s *stateTable) handle(_ context.Context, r *kgo.Record) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	sr := stateRec{partition: r.Partition, offset: r.Offset, key: string(r.Key), value: string(r.Value), tombstone: r.Value == nil}
	s.seen = append(s.seen, sr)
	if sr.tombstone {
		delete(s.rows, sr.key)
	} else {
		s.rows[sr.key] = sr.value
	}
	return nil
}

func (s *stateTable) snapshot() (map[string]string, []stateRec) {
	s.mu.Lock()
	defer s.mu.Unlock()
	rows := map[string]string{}
	for k, v := range s.rows {
		rows[k] = v
	}
	return rows, append([]stateRec(nil), s.seen...)
}

func (s *stateTable) count() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return len(s.seen)
}

func (s *stateTable) waitCount(t *testing.T, n int) {
	t.Helper()
	deadline := time.Now().Add(wait)
	for s.count() < n {
		if time.Now().After(deadline) {
			t.Fatalf("%d records handled, want %d", s.count(), n)
		}
		time.Sleep(10 * time.Millisecond)
	}
}

// produceState writes key/value pairs to a partition; a nil value is a tombstone. It returns the
// latest value per key the writes leave.
func produceState(t *testing.T, c *consumetest.Cluster, topic string, partition int32, kvs [][2]*string, into map[string]string) {
	t.Helper()
	for _, kv := range kvs {
		var v []byte
		if kv[1] != nil {
			v = []byte(*kv[1])
		}
		c.Produce(t, topic, partition, []byte(*kv[0]), v)
		if kv[1] == nil {
			delete(into, *kv[0])
		} else {
			into[*kv[0]] = *kv[1]
		}
	}
}

func s(v string) *string { return &v }

// prices writes a price history to three partitions: updates of the same key, one
// deletion, and a key that comes back after its deletion.
func prices(t *testing.T, c *consumetest.Cluster) (map[string]string, map[int32]int64) {
	t.Helper()
	want := map[string]string{}
	produceState(t, c, "prices.state", 0, [][2]*string{
		{s("SKU-1001|201"), s("price_minor=409")},
		{s("SKU-1002|201"), s("price_minor=129")},
		{s("SKU-1001|201"), s("price_minor=389")},
		{s("SKU-1003|201"), s("price_minor=59")},
	}, want)
	produceState(t, c, "prices.state", 1, [][2]*string{
		{s("SKU-2001|207"), s("price_minor=79")},
		{s("SKU-2002|207"), s("price_minor=9")},
		{s("SKU-2002|207"), nil},
		{s("SKU-2001|207"), s("price_minor=99")},
	}, want)
	produceState(t, c, "prices.state", 2, [][2]*string{
		{s("SKU-3001|209"), s("price_minor=1009")},
		{s("SKU-3001|209"), nil},
		{s("SKU-3001|209"), s("price_minor=609")},
	}, want)
	return want, c.HighWatermarks(t, "prices.state")
}

func stateCfg() consume.Config {
	cfg := cfgFor("price-state", "prices.state")
	return cfg
}

func TestBootstrapReadsPartitionByPartitionThenCommitsTheWatermarks(t *testing.T) {
	c := consumetest.New(t, nil)
	c.CreateTopic(t, "prices.state", 3, compacted)
	want, ends := prices(t, c)

	table := newStateTable()
	cfg := stateCfg()
	stop := c.StartFunc(t, func(ctx context.Context) error { return consume.Bootstrap(ctx, c.Fast(cfg), table.handle) })
	c.WaitCommitted(t, "price-state", "prices.state", ends, wait)
	table.waitCount(t, 11)
	stop()

	rows, seen := table.snapshot()
	if fmt.Sprint(rows) != fmt.Sprint(want) {
		t.Errorf("state after bootstrap %v, want %v", rows, want)
	}
	// Arrival order is fixed: partition 0 to its watermark, then 1, then 2.
	if !sort.SliceIsSorted(seen, func(i, j int) bool {
		if seen[i].partition != seen[j].partition {
			return seen[i].partition < seen[j].partition
		}
		return seen[i].offset < seen[j].offset
	}) {
		t.Errorf("arrival order %v, want by partition, then by offset", order(seen))
	}
	if len(seen) != 11 {
		t.Errorf("%d records handed to the handler, want 11 (every record, tombstones included)", len(seen))
	}
	tombstones := 0
	for _, r := range seen {
		if r.tombstone {
			tombstones++
		}
	}
	if tombstones != 2 {
		t.Errorf("%d tombstones handed over with a nil value, want 2", tombstones)
	}
	for p, md := range c.CommittedMetadata(t, "price-state", "prices.state") {
		if md != "bootstrap" {
			t.Errorf("partition %d committed with metadata %q, want \"bootstrap\"", p, md)
		}
	}
}

func order(seen []stateRec) []string {
	out := make([]string, 0, len(seen))
	for _, r := range seen {
		out = append(out, fmt.Sprintf("%d@%d", r.partition, r.offset))
	}
	return out
}

func TestBootstrapCommitsNothingUntilEveryPartitionIsRead(t *testing.T) {
	c := consumetest.New(t, nil)
	c.CreateTopic(t, "prices.state", 3, compacted)
	_, ends := prices(t, c)

	gate := consumetest.NewGate()
	table := newStateTable()
	h := func(ctx context.Context, r *kgo.Record) error {
		if r.Partition == 2 && r.Offset == 0 {
			if err := gate.Enter(ctx); err != nil {
				return err
			}
		}
		return table.handle(ctx, r)
	}
	stop := c.StartFunc(t, func(ctx context.Context) error { return consume.Bootstrap(ctx, c.Fast(stateCfg()), h) })
	gate.Wait(t, 1, wait)
	if got := c.Committed(t, "price-state", "prices.state"); len(got) != 0 {
		t.Fatalf("offsets %v committed while the last partition was still being read", got)
	}
	if n := table.count(); n != 8 {
		t.Fatalf("%d records handled before partition 2, want 8 (partitions 0 and 1 in full)", n)
	}
	gate.Open()
	c.WaitCommitted(t, "price-state", "prices.state", ends, wait)
	stop()
}

func TestBootstrapHandsLaterRecordsToTheLiveConsumerOnce(t *testing.T) {
	c := consumetest.New(t, nil)
	c.CreateTopic(t, "prices.state", 3, compacted)
	want, ends := prices(t, c)

	gate := consumetest.NewGate()
	table := newStateTable()
	h := func(ctx context.Context, r *kgo.Record) error {
		if r.Partition == 1 && r.Offset == 0 {
			if err := gate.Enter(ctx); err != nil {
				return err
			}
		}
		return table.handle(ctx, r)
	}
	stop := c.StartFunc(t, func(ctx context.Context) error { return consume.Bootstrap(ctx, c.Fast(stateCfg()), h) })
	gate.Wait(t, 1, wait)
	// Written to partition 0 after its bootstrap read ended, and to partition 2 before its read
	// began: both are past the captured watermarks, so the live consumer delivers them.
	produceState(t, c, "prices.state", 0, [][2]*string{{s("SKU-1002|201"), s("price_minor=119")}}, want)
	produceState(t, c, "prices.state", 2, [][2]*string{{s("SKU-3002|209"), s("price_minor=19")}}, want)
	gate.Open()
	ends[0]++
	ends[2]++
	c.WaitCommitted(t, "price-state", "prices.state", ends, wait)
	table.waitCount(t, 13)
	stop()

	rows, seen := table.snapshot()
	if fmt.Sprint(rows) != fmt.Sprint(want) {
		t.Errorf("state %v, want %v", rows, want)
	}
	count := map[string]int{}
	for _, r := range seen {
		count[fmt.Sprintf("%d@%d", r.partition, r.offset)]++
	}
	for k, n := range count {
		if n != 1 {
			t.Errorf("record %s handled %d times", k, n)
		}
	}
	if len(seen) != 13 {
		t.Errorf("%d records handled, want 13", len(seen))
	}
}

func TestBootstrapIsSkippedWhenTheGroupHasOffsets(t *testing.T) {
	c := consumetest.New(t, nil)
	c.CreateTopic(t, "prices.state", 3, compacted)
	_, ends := prices(t, c)

	first := newStateTable()
	stop := c.StartFunc(t, func(ctx context.Context) error { return consume.Bootstrap(ctx, c.Fast(stateCfg()), first.handle) })
	c.WaitCommitted(t, "price-state", "prices.state", ends, wait)
	stop()

	// A restart: the group has offsets, so only what came after is delivered.
	c.Produce(t, "prices.state", 1, []byte("SKU-2003|207"), []byte("price_minor=39"))
	second := newStateTable()
	stop = c.StartFunc(t, func(ctx context.Context) error { return consume.Bootstrap(ctx, c.Fast(stateCfg()), second.handle) })
	second.waitCount(t, 1)
	ends[1]++
	c.WaitCommitted(t, "price-state", "prices.state", ends, wait)
	stop()
	_, seen := second.snapshot()
	if len(seen) != 1 || seen[0].key != "SKU-2003|207" {
		t.Errorf("the restart handled %v, want only the record written after the first run", order(seen))
	}
}

func TestBootstrapOfACompactedLogEndsInTheSameState(t *testing.T) {
	c := consumetest.New(t, nil)
	c.CreateTopic(t, "prices.state", 3, compacted)
	want, ends := prices(t, c)
	c.Compact()
	if got := c.HighWatermarks(t, "prices.state"); fmt.Sprint(got) != fmt.Sprint(ends) {
		t.Fatalf("compaction moved the watermarks: %v, then %v", ends, got)
	}

	table := newStateTable()
	stop := c.StartFunc(t, func(ctx context.Context) error { return consume.Bootstrap(ctx, c.Fast(stateCfg()), table.handle) })
	c.WaitCommitted(t, "price-state", "prices.state", ends, wait)
	stop()
	rows, seen := table.snapshot()
	// Compaction may drop superseded records; the state built from what is left is the same.
	if fmt.Sprint(rows) != fmt.Sprint(want) {
		t.Errorf("state from the compacted log %v, want %v", rows, want)
	}
	if len(seen) > 11 {
		t.Errorf("%d records from a compacted log of 11 writes", len(seen))
	}
}

func TestBootstrapStartsAtTheLogStartAndSkipsEmptyPartitions(t *testing.T) {
	c := consumetest.New(t, nil)
	// DeleteRecords is refused on a compact-only topic; retention applies to compact,delete.
	c.CreateTopic(t, "prices.state", 3, map[string]string{"cleanup.policy": "compact,delete"})
	want := map[string]string{}
	produceState(t, c, "prices.state", 0, [][2]*string{
		{s("SKU-1001|201"), s("price_minor=19")},
		{s("SKU-1001|201"), s("price_minor=29")},
		{s("SKU-1002|201"), s("price_minor=39")},
	}, want)
	produceState(t, c, "prices.state", 2, [][2]*string{{s("SKU-3001|209"), s("price_minor=49")}}, want)
	c.DeleteRecordsBefore(t, "prices.state", 0, 1)

	table := newStateTable()
	stop := c.StartFunc(t, func(ctx context.Context) error { return consume.Bootstrap(ctx, c.Fast(stateCfg()), table.handle) })
	c.WaitCommitted(t, "price-state", "prices.state", map[int32]int64{0: 3, 1: 0, 2: 1}, wait)
	stop()
	_, seen := table.snapshot()
	if fmt.Sprint(order(seen)) != "[0@1 0@2 2@0]" {
		t.Errorf("handled %v, want [0@1 0@2 2@0]: from the log start, nothing from the empty partition", order(seen))
	}
}

func TestBootstrapRetriesTransientErrorsAndDeadLettersPermanentOnes(t *testing.T) {
	c := consumetest.New(t, nil)
	c.CreateTopic(t, "prices.state", 3, compacted)
	_, ends := prices(t, c)
	cfg := stateCfg()
	cfg.DLQ = c.DLQ(t, cfg.Group, "sy-prices-test")

	table := newStateTable()
	var mu sync.Mutex
	tries := map[string]int{}
	h := func(ctx context.Context, r *kgo.Record) error {
		k := fmt.Sprintf("%d@%d", r.Partition, r.Offset)
		mu.Lock()
		tries[k]++
		n := tries[k]
		mu.Unlock()
		switch k {
		case "0@1":
			if n < 3 {
				return errDown
			}
		case "1@3":
			return consume.Permanent(dlq.ReasonInvalid, errors.New("negative price_minor"))
		}
		return table.handle(ctx, r)
	}
	stop := c.StartFunc(t, func(ctx context.Context) error { return consume.Bootstrap(ctx, c.Fast(cfg), h) })
	c.WaitCommitted(t, "price-state", "prices.state", ends, wait)
	stop()
	mu.Lock()
	defer mu.Unlock()
	if tries["0@1"] != 3 {
		t.Errorf("the failing record was tried %d times, want 3", tries["0@1"])
	}
	if tries["1@3"] != 1 {
		t.Errorf("the permanent record was tried %d times, want 1", tries["1@3"])
	}
	letters := c.Letters(t, cfg.Group)
	if len(letters) != 1 || letters[0].OriginPartition != 1 || letters[0].OriginOffset != 3 {
		t.Errorf("letters %+v, want one for prices.state/1@3", letters)
	}
}

func TestBootstrapReadsExactlyOneTopic(t *testing.T) {
	consumetest.New(t, nil)
	cfg := cfgFor("price-state", "prices.state", "orders.v2")
	err := consume.Bootstrap(context.Background(), cfg, func(context.Context, *kgo.Record) error { return nil })
	if err == nil {
		t.Fatal("Bootstrap of two topics = nil, want an error")
	}
}
