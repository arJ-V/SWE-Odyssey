package streamctl

// streamctl inspect: reading a topic's records as they are on the broker, decoded with their
// writer schemas (runbooks: partition stall, dead-letter triage). Each test lays out a small
// orders topic and reads it the way an on-call engineer would.

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	avroorders "streamyard/gen/avro/orders"
	"streamyard/pkg/codec"
)

var scAt = time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)

// scOrdersTopic writes to orders.v2 (3 partitions):
//
//	partition 0: three Avro orders of store 207 (writer 504), at 12:00, 12:01, 12:02
//	partition 1: an order of store 212 (writer 502), a JSON value, a tombstone, bytes that are neither
//	partition 2: an order whose body ends four bytes early
func scOrdersTopic(t *testing.T) *scEnv {
	t.Helper()
	e := newSCEnv(t, map[string]int32{"orders.v2": 3})
	for v := 1; v <= 4; v++ {
		e.reg.registerFile(t, "orders.v2-value", v, 500+v)
	}
	w4, err := codec.NewWriter[avroorders.Order](504, scSchemaFile(t, "orders.v2-value", 4))
	if err != nil {
		t.Fatal(err)
	}
	order := func(id, store, cur string, total int64) avroorders.Order {
		return avroorders.Order{OrderID: id, StoreID: store, OccurredAt: scAt, Currency: cur, TotalMinor: total,
			Lines:      []avroorders.OrderLine{{SKU: "SKU-1", Qty: 1, UnitPriceMinor: total, LineTotalMinor: total}},
			Fulfilment: avroorders.FulfilmentChannelStorePickup, DeliverySpeed: avroorders.DeliverySpeedStandard}
	}
	cl := e.Client(t, kgo.RecordPartitioner(kgo.ManualPartitioner()))
	put := func(p int32, key string, value []byte, at time.Time, headers ...kgo.RecordHeader) {
		r := &kgo.Record{Topic: "orders.v2", Partition: p, Key: []byte(key), Value: value, Timestamp: at, Headers: headers}
		if err := cl.ProduceSync(context.Background(), r).FirstErr(); err != nil {
			t.Fatal(err)
		}
	}
	for i, id := range []string{"O-40801", "O-40802", "O-40803"} {
		v, err := w4.Encode(order(id, "207", "EUR", int64(100*(i+1))))
		if err != nil {
			t.Fatal(err)
		}
		put(0, "207", v, scAt.Add(time.Duration(i)*time.Minute), kgo.RecordHeader{Key: "trace-id", Value: []byte("t" + id[2:])})
	}
	v2, err := codec.EncodeGeneric(502, scSchemaFile(t, "orders.v2-value", 2), map[string]any{
		"order_id": "O-40811", "store_id": "212", "occurred_at": scAt, "currency": "GBP", "total_minor": int64(999),
		"lines":      []any{map[string]any{"sku": "SKU-2", "qty": 1, "unit_price_minor": int64(999), "line_total_minor": int64(999)}},
		"fulfilment": "LOCKER", "coupon_code": nil, "customer_id": map[string]any{"string": "C-41001"},
	})
	if err != nil {
		t.Fatal(err)
	}
	put(1, "212", v2, scAt)
	put(1, "212", []byte(`{"note":"written by hand","order_id":"O-40812"}`), scAt.Add(time.Minute))
	put(1, "212", nil, scAt.Add(2*time.Minute))
	put(1, "212", []byte{0xff, 0xfe, 0x01}, scAt.Add(3*time.Minute))
	full, err := w4.Encode(order("O-40821", "209", "EUR", 4200))
	if err != nil {
		t.Fatal(err)
	}
	put(2, "209", full[:len(full)-4], scAt)
	return e
}

func TestInspectListsRecordsWithoutDecoding(t *testing.T) {
	scOrdersTopic(t)
	code, out, _ := scRun(t, "inspect", "orders.v2", "--partition", "0")
	lines := scLines(out)
	if code != 0 || len(lines) != 3 {
		t.Fatalf("exit %d:\n%s", code, out)
	}
	if !strings.HasPrefix(lines[0], "orders.v2/0@0 key=207 trace-id=t40801 value=") || !strings.HasSuffix(lines[0], " bytes") {
		t.Errorf("line %q", lines[0])
	}
}

func TestInspectDecodesWithTheWriterSchema(t *testing.T) {
	scOrdersTopic(t)
	code, out, _ := scRun(t, "inspect", "orders.v2", "--partition", "0", "--offset", "1", "--count", "1", "--decode", "--show-broker-time")
	lines := scLines(out)
	if code != 0 || len(lines) != 1 {
		t.Fatalf("exit %d:\n%s", code, out)
	}
	l := lines[0]
	prefix := "orders.v2/0@1 key=207 broker_time=2026-06-09T12:01:00.000Z trace-id=t40802 schema=504 "
	if !strings.HasPrefix(l, prefix) {
		t.Fatalf("line %q, want it to start %q", l, prefix)
	}
	var v map[string]any
	if err := json.Unmarshal([]byte(strings.TrimPrefix(l, prefix)), &v); err != nil {
		t.Fatalf("the value is not JSON: %v: %s", err, l)
	}
	if v["order_id"] != "O-40802" || v["occurred_at"] != "2026-06-09T12:00:00.000Z" || v["total_minor"] != float64(200) || v["coupon_code"] != nil {
		t.Errorf("value %v", v)
	}
}

// Every kind of value a stalled partition can hold, as inspect shows it: an older writer, JSON
// without the magic byte, a tombstone, bytes that are neither, and a body shorter than its datum.
func TestInspectShowsWhatCannotBeDecoded(t *testing.T) {
	scOrdersTopic(t)
	_, out, _ := scRun(t, "inspect", "orders.v2", "--partition", "1", "--decode")
	lines := scLines(out)
	if len(lines) != 4 {
		t.Fatalf("partition 1:\n%s", out)
	}
	if !strings.HasPrefix(lines[0], "orders.v2/1@0 key=212 schema=502 {") || !strings.Contains(lines[0], `"customer_id":"C-41001"`) {
		t.Errorf("older writer: %q", lines[0])
	}
	if lines[1] != `orders.v2/1@1 key=212 not Avro (no magic byte): {"note":"written by hand","order_id":"O-40812"}` {
		t.Errorf("JSON: %q", lines[1])
	}
	if lines[2] != "orders.v2/1@2 key=212 tombstone" {
		t.Errorf("tombstone: %q", lines[2])
	}
	if lines[3] != "orders.v2/1@3 key=212 undecodable: not Avro (no magic byte), 3 bytes" {
		t.Errorf("garbage: %q", lines[3])
	}
	_, out, _ = scRun(t, "inspect", "orders.v2", "--partition", "2", "--decode")
	if !strings.HasPrefix(out, "orders.v2/2@0 key=209 schema=504 undecodable: ") {
		t.Errorf("short body: %q", out)
	}
}

func TestInspectFilters(t *testing.T) {
	scOrdersTopic(t)
	_, out, _ := scRun(t, "inspect", "orders.v2", "--key", "212")
	if lines := scLines(out); len(lines) != 4 || !strings.HasPrefix(lines[0], "orders.v2/1@0 ") {
		t.Fatalf("--key 212:\n%s", out)
	}
	_, out, _ = scRun(t, "inspect", "orders.v2", "--store", "209")
	if lines := scLines(out); len(lines) != 1 || !strings.HasPrefix(lines[0], "orders.v2/2@0 key=209 ") {
		t.Fatalf("--store 209:\n%s", out)
	}
	_, out, _ = scRun(t, "inspect", "orders.v2", "--key-prefix", "20")
	if lines := scLines(out); len(lines) != 4 {
		t.Fatalf("--key-prefix 20:\n%s", out)
	}
	_, out, _ = scRun(t, "inspect", "orders.v2", "--tombstones")
	if out != "orders.v2/1@2 key=212 tombstone\n" {
		t.Fatalf("--tombstones: %q", out)
	}
	_, out, _ = scRun(t, "inspect", "orders.v2", "--key", "901")
	if out != "inspect: no matching records in orders.v2\n" {
		t.Fatalf("no match: %q", out)
	}
	_, out, _ = scRun(t, "inspect", "orders.v2", "--count", "2")
	if lines := scLines(out); len(lines) != 2 {
		t.Fatalf("--count 2:\n%s", out)
	}
}

func TestInspectFromAGroupAndFromATime(t *testing.T) {
	e := scOrdersTopic(t)
	e.Seed(t, "orders-sink", "orders.v2", map[int32]int64{0: 2, 1: 4, 2: 0}, "")
	_, out, _ := scRun(t, "inspect", "orders.v2", "--from-group", "orders-sink")
	lines := scLines(out)
	if len(lines) != 2 || !strings.HasPrefix(lines[0], "orders.v2/0@2 ") || !strings.HasPrefix(lines[1], "orders.v2/2@0 ") {
		t.Fatalf("--from-group: what the group has not consumed yet:\n%s", out)
	}
	_, out, _ = scRun(t, "inspect", "orders.v2", "--partition", "0", "--from-time", "2026-06-09T12:00:30Z")
	if lines := scLines(out); len(lines) != 2 || !strings.HasPrefix(lines[0], "orders.v2/0@1 ") {
		t.Fatalf("--from-time:\n%s", out)
	}
	code, _, errOut := scRun(t, "inspect", "orders.v2", "--from-time", "noon")
	if code != 2 || !strings.HasPrefix(errOut, "streamctl inspect: --from-time: ") {
		t.Fatalf("a bad time: %d %q", code, errOut)
	}
}

// --scan reads the whole topic and summarises its writers: the first thing to run when a
// partition stops.
func TestInspectScan(t *testing.T) {
	scOrdersTopic(t)
	code, out, _ := scRun(t, "inspect", "orders.v2", "--scan")
	lines := scLines(out)
	if code != 0 || len(lines) != 4 {
		t.Fatalf("exit %d:\n%s", code, out)
	}
	if lines[0] != "orders.v2: 8 records, 1 tombstones, 2 not Avro (no magic byte)" {
		t.Errorf("summary %q", lines[0])
	}
	if lines[1] != "  writer schema 502: 1 records, broker time 2026-06-09T12:00:00Z .. 2026-06-09T12:00:00Z" {
		t.Errorf("writer 502: %q", lines[1])
	}
	if lines[2] != "  writer schema 504: 4 records, broker time 2026-06-09T12:00:00Z .. 2026-06-09T12:02:00Z" {
		t.Errorf("writer 504: %q", lines[2])
	}
	if !strings.HasPrefix(lines[3], "  undecodable (1): ") {
		t.Errorf("undecodable: %q", lines[3])
	}
}

func TestInspectOfAMissingTopicOrPartition(t *testing.T) {
	scOrdersTopic(t)
	code, _, errOut := scRun(t, "inspect", "orders.v3")
	if code != 1 || !strings.Contains(errOut, "orders.v3") {
		t.Fatalf("%d %q", code, errOut)
	}
	code, _, errOut = scRun(t, "inspect", "orders.v2", "--partition", "7")
	if code != 1 || errOut != "inspect: orders.v2 has no partition 7\n" {
		t.Fatalf("%d %q", code, errOut)
	}
}

func TestPlain(t *testing.T) {
	in := map[string]any{
		"order_id":    "O-1",
		"customer_id": map[string]any{"string": "C-1"},
		"source":      map[string]any{"sy.orders.Source": map[string]any{"device_id": "T1", "firmware": nil}},
		"occurred_at": time.Date(2026, 6, 9, 12, 0, 0, 5e6, time.UTC),
		"raw":         []byte{0xca, 0xfe},
		"lines":       []any{map[string]any{"qty": 1}},
		"labels":      map[string]any{"a": "b"},
	}
	got := plain(in).(map[string]any)
	if got["customer_id"] != "C-1" || got["occurred_at"] != "2026-06-09T12:00:00.005Z" || got["raw"] != "cafe" {
		t.Errorf("%v", got)
	}
	if src := got["source"].(map[string]any); src["device_id"] != "T1" {
		t.Errorf("source %v", got["source"])
	}
	if labels := got["labels"].(map[string]any); labels["a"] != "b" {
		t.Errorf("a one-entry map whose key is not a type name stays a map: %v", got["labels"])
	}
}
