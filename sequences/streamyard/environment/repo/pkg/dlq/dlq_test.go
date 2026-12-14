package dlq_test

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/dlq"
	"streamyard/pkg/topics"
)

// Dead letters (ADR 0003): Send writes the original key and value with the envelope v2 headers
// and waits for the broker; Parse reads v2 and the older v1 envelope; deploy/dlq.yaml lists the
// topics sy-audit indexes.

func record(topic string, partition int32, offset int64, key, value string) *kgo.Record {
	return &kgo.Record{Topic: topic, Partition: partition, Offset: offset, Key: []byte(key), Value: []byte(value)}
}

func TestReasons(t *testing.T) {
	for _, r := range []string{dlq.ReasonInvalid, dlq.ReasonUndecodable, dlq.ReasonLate} {
		if !dlq.ValidReason(r) {
			t.Errorf("ValidReason(%q) = false", r)
		}
	}
	for _, r := range []string{"", "Invalid", "poison", "retry", "late "} {
		if dlq.ValidReason(r) {
			t.Errorf("ValidReason(%q) = true; the reasons are invalid, undecodable and late", r)
		}
	}
}

func TestSendWritesTheOriginalBytesAndTheV2Envelope(t *testing.T) {
	c := consumetest.New(t, nil)
	w := c.DLQ(t, "payments-sink", "sy-payments")
	if w.Topic() != "dlq.payments-sink" || w.Group() != "payments-sink" {
		t.Fatalf("writer topic %q group %q", w.Topic(), w.Group())
	}
	value := []byte{0, 0, 0, 0, 9, 0xfe, 0xff}
	rec := &kgo.Record{Topic: "payments.v1", Partition: 4, Offset: 120_331, Key: []byte("O-41207"), Value: value}
	before := time.Now().UTC().Add(-time.Second)
	if err := w.Send(context.Background(), rec, dlq.ReasonUndecodable, errors.New("decode: header: not Avro")); err != nil {
		t.Fatal(err)
	}
	recs := c.Records(t, "dlq.payments-sink", 0)
	if len(recs) != 1 {
		t.Fatalf("%d records on the dead-letter topic, want 1", len(recs))
	}
	got := recs[0]
	if string(got.Key) != "O-41207" || string(got.Value) != string(value) {
		t.Errorf("letter key %q value % x: the original bytes, unchanged", got.Key, got.Value)
	}
	want := map[string]string{
		dlq.HeaderOriginTopic:     "payments.v1",
		dlq.HeaderOriginPartition: "4",
		dlq.HeaderOriginOffset:    "120331",
		dlq.HeaderReason:          "undecodable",
		dlq.HeaderError:           "decode: header: not Avro",
		dlq.HeaderConsumer:        "sy-payments",
	}
	for k, v := range want {
		if h := consumetest.Header(got, k); h != v {
			t.Errorf("header %s = %q, want %q", k, h, v)
		}
	}
	deadAt, err := time.Parse(time.RFC3339Nano, consumetest.Header(got, dlq.HeaderDeadAt))
	if err != nil {
		t.Fatalf("%s: %v", dlq.HeaderDeadAt, err)
	}
	if deadAt.Before(before) || !strings.HasSuffix(consumetest.Header(got, dlq.HeaderDeadAt), "Z") {
		t.Errorf("%s = %q, want a UTC time of this run", dlq.HeaderDeadAt, consumetest.Header(got, dlq.HeaderDeadAt))
	}
	if n := len(got.Headers); n != 7 {
		t.Errorf("%d headers, want the 7 of envelope v2", n)
	}
}

func TestSendRefusesAnUnknownReason(t *testing.T) {
	c := consumetest.New(t, nil)
	w := c.DLQ(t, "orders-sink", "sy-orders")
	err := w.Send(context.Background(), record("orders.v2", 0, 1, "201", "x"), "retry-later", errors.New("x"))
	if err == nil || !strings.Contains(err.Error(), "unknown reason") {
		t.Fatalf("Send with reason retry-later = %v, want a refusal", err)
	}
	if n := c.HighWatermarks(t, "dlq.orders-sink")[0]; n != 0 {
		t.Errorf("%d letters written for a refused reason", n)
	}
}

func TestSendCapsTheErrorText(t *testing.T) {
	c := consumetest.New(t, nil)
	w := c.DLQ(t, "orders-sink", "sy-orders")
	long := strings.Repeat("resolution failed; ", 300)
	if err := w.Send(context.Background(), record("orders.v2", 1, 9, "209", "v"), dlq.ReasonInvalid, errors.New(long)); err != nil {
		t.Fatal(err)
	}
	if err := w.Send(context.Background(), record("orders.v2", 1, 10, "209", "v"), dlq.ReasonLate, nil); err != nil {
		t.Fatal(err)
	}
	letters := c.Letters(t, "orders-sink")
	if len(letters) != 2 {
		t.Fatalf("%d letters, want 2", len(letters))
	}
	if n := len(letters[0].Error); n != 2000 {
		t.Errorf("error text of %d bytes, want it cut at 2000", n)
	}
	if letters[1].Error != "" {
		t.Errorf("a nil cause gave error text %q, want empty", letters[1].Error)
	}
}

func TestSendFailsWhenTheTopicCannotTakeTheLetter(t *testing.T) {
	c := consumetest.New(t, nil)
	// No dead-letter topic, and a producer that gives up quickly.
	cl := c.Client(t, kgo.RecordDeliveryTimeout(time.Second), kgo.UnknownTopicRetries(1))
	w := dlq.NewWriter(cl, "prices-sink", "sy-prices")
	err := w.Send(context.Background(), record("prices.v1", 2, 77, "201", "v"), dlq.ReasonInvalid, errors.New("x"))
	if err == nil {
		t.Fatal("Send to a topic that does not exist = nil; the runner would commit past a lost letter")
	}
	for _, part := range []string{"prices.v1/2@77", "dlq.prices-sink"} {
		if !strings.Contains(err.Error(), part) {
			t.Errorf("error %q does not name %s", err, part)
		}
	}
}

func TestSendInANamespace(t *testing.T) {
	c := consumetest.New(t, nil)
	t.Setenv("SY_NAMESPACE", "sbx3")
	w := c.DLQ(t, "orders-sink", "sy-orders")
	if w.Topic() != "sbx3.dlq.orders-sink" {
		t.Fatalf("writer topic %q, want sbx3.dlq.orders-sink", w.Topic())
	}
	if err := w.Send(context.Background(), record("sbx3.orders.v2", 5, 3, "221", "v"), dlq.ReasonInvalid, errors.New("x")); err != nil {
		t.Fatal(err)
	}
	letters := c.Letters(t, "orders-sink")
	if len(letters) != 1 {
		t.Fatalf("%d letters on %s, want 1", len(letters), topics.DLQ("orders-sink"))
	}
	if letters[0].OriginTopic != "orders.v2" {
		t.Errorf("origin topic %q, want the logical name (the namespace is the letter topic's)", letters[0].OriginTopic)
	}
}

func TestParseReadsBackWhatSendWrote(t *testing.T) {
	c := consumetest.New(t, nil)
	w := c.DLQ(t, "refunds-sink", "sy-refunds")
	in := record("refunds.v1", 2, 4410, "O-42001", "refund body")
	if err := w.Send(context.Background(), in, dlq.ReasonInvalid, errors.New("refund_minor is zero")); err != nil {
		t.Fatal(err)
	}
	rec := c.Records(t, "dlq.refunds-sink", 0)[0]
	l, err := dlq.Parse(rec)
	if err != nil {
		t.Fatal(err)
	}
	if l.Envelope != 2 || l.OriginTopic != "refunds.v1" || l.OriginPartition != 2 || l.OriginOffset != 4410 ||
		l.Reason != "invalid" || l.Error != "refund_minor is zero" || l.Consumer != "sy-refunds" {
		t.Errorf("parsed %+v", l)
	}
	if l.Topic != "dlq.refunds-sink" || l.Partition != 0 || l.Offset != 0 {
		t.Errorf("letter position %s/%d@%d", l.Topic, l.Partition, l.Offset)
	}
	if string(l.Key) != "O-42001" || string(l.Value) != "refund body" {
		t.Errorf("key %q value %q", l.Key, l.Value)
	}
	if l.DeadAt.IsZero() {
		t.Error("dead-at not parsed")
	}
}

func TestParseReadsEnvelopeV1(t *testing.T) {
	ts := time.Date(2026, 8, 3, 14, 2, 11, 0, time.FixedZone("CEST", 2*3600))
	rec := &kgo.Record{
		Topic: "dlq.payments-sink", Partition: 0, Offset: 12, Timestamp: ts,
		Key: []byte("O-40001"), Value: []byte("v"),
		Headers: []kgo.RecordHeader{
			{Key: "x-origin-topic", Value: []byte("payments.v1")},
			{Key: "x-origin-partition", Value: []byte("3")},
			{Key: "x-origin-offset", Value: []byte("88123")},
			{Key: "x-error", Value: []byte("currency is not ISO 4217")},
			{Key: "x-consumer", Value: []byte("sy-payments")},
		},
	}
	l, err := dlq.Parse(rec)
	if err != nil {
		t.Fatal(err)
	}
	if l.Envelope != 1 {
		t.Errorf("envelope v%d, want v1", l.Envelope)
	}
	if l.OriginTopic != "payments.v1" || l.OriginPartition != 3 || l.OriginOffset != 88123 {
		t.Errorf("origin %s/%d@%d", l.OriginTopic, l.OriginPartition, l.OriginOffset)
	}
	if l.Reason != dlq.ReasonInvalid {
		t.Errorf("v1 reason %q: v1 letters carry none and are read as invalid", l.Reason)
	}
	if l.Error != "currency is not ISO 4217" || l.Consumer != "sy-payments" {
		t.Errorf("error %q consumer %q", l.Error, l.Consumer)
	}
	if !l.DeadAt.Equal(ts) || l.DeadAt.Location() != time.UTC {
		t.Errorf("v1 dead-at %v, want the record's timestamp in UTC (%v)", l.DeadAt, ts.UTC())
	}
}

func TestParsePrefersV2WhenBothEnvelopesArePresent(t *testing.T) {
	rec := &kgo.Record{Headers: []kgo.RecordHeader{
		{Key: "x-origin-topic", Value: []byte("old.topic")},
		{Key: dlq.HeaderOriginTopic, Value: []byte("payments.v1")},
		{Key: dlq.HeaderReason, Value: []byte("late")},
	}}
	l, err := dlq.Parse(rec)
	if err != nil || l.Envelope != 2 || l.OriginTopic != "payments.v1" || l.Reason != "late" {
		t.Errorf("Parse = %+v, %v", l, err)
	}
}

func TestParseOfARecordWithoutAnEnvelope(t *testing.T) {
	for _, rec := range []*kgo.Record{
		{Value: []byte("v")},
		{Headers: []kgo.RecordHeader{{Key: "traceparent", Value: []byte("00-abc")}}},
		{Headers: []kgo.RecordHeader{{Key: dlq.HeaderOriginTopic, Value: nil}}},
	} {
		if _, err := dlq.Parse(rec); !errors.Is(err, dlq.ErrNotALetter) {
			t.Errorf("Parse(headers %v) = %v, want ErrNotALetter", rec.Headers, err)
		}
	}
}

func TestParseToleratesBadNumbersAndTimes(t *testing.T) {
	rec := &kgo.Record{Headers: []kgo.RecordHeader{
		{Key: dlq.HeaderOriginTopic, Value: []byte("orders.v2")},
		{Key: dlq.HeaderOriginPartition, Value: []byte("two")},
		{Key: dlq.HeaderOriginOffset, Value: []byte("")},
		{Key: dlq.HeaderDeadAt, Value: []byte("yesterday")},
	}}
	l, err := dlq.Parse(rec)
	if err != nil {
		t.Fatal(err)
	}
	if l.OriginPartition != 0 || l.OriginOffset != 0 || !l.DeadAt.IsZero() {
		t.Errorf("unparseable headers gave %d, %d, %v; want zero values", l.OriginPartition, l.OriginOffset, l.DeadAt)
	}
}

func writeRegistry(t *testing.T, body string) string {
	t.Helper()
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "deploy"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, dlq.RegistryPath), []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
	return root
}

func TestLoadRegistry(t *testing.T) {
	root := writeRegistry(t, `topics:
  - group: orders-sink
    owner: streaming-data
  - group: orders-preview
    owner: streaming-data
    retired: true
    note: the preview consumer was removed; its letters stay indexed
`)
	r, err := dlq.LoadRegistry(root)
	if err != nil {
		t.Fatal(err)
	}
	if !r.Has("orders-sink") || !r.Has("orders-preview") || r.Has("payments-sink") {
		t.Errorf("Has: %+v", r.Topics)
	}
	if got := strings.Join(r.TopicNames(), ","); got != "dlq.orders-sink,dlq.orders-preview" {
		t.Errorf("TopicNames = %s", got)
	}
	if !r.Topics[1].Retired || r.Topics[1].Note == "" {
		t.Errorf("retired entry read as %+v", r.Topics[1])
	}
}

func TestTopicNamesAreLogicalInANamespace(t *testing.T) {
	t.Setenv("SY_NAMESPACE", "sbx1")
	r, err := dlq.LoadRegistry(writeRegistry(t, "topics:\n  - group: orders-sink\n"))
	if err != nil {
		t.Fatal(err)
	}
	if got := r.TopicNames(); len(got) != 1 || got[0] != "dlq.orders-sink" {
		t.Errorf("TopicNames in a namespace = %v, want the logical dlq.orders-sink (callers add the namespace)", got)
	}
}

func TestLoadRegistryRefusals(t *testing.T) {
	for name, body := range map[string]string{
		"no group":   "topics:\n  - owner: streaming-data\n",
		"twice":      "topics:\n  - group: orders-sink\n  - group: orders-sink\n",
		"not yaml":   "topics: [\n",
		"wrong type": "topics: orders-sink\n",
	} {
		if _, err := dlq.LoadRegistry(writeRegistry(t, body)); err == nil {
			t.Errorf("%s: LoadRegistry = nil error", name)
		}
	}
	if _, err := dlq.LoadRegistry(t.TempDir()); err == nil {
		t.Error("LoadRegistry without deploy/dlq.yaml = nil error")
	}
}

// The repository's own registry loads, and every service that dead-letters is in it (the gate's
// H3-dlq-registry, checked here so a unit test run catches it too).
func TestTheRepositorysRegistryCoversEveryDeadLetteringService(t *testing.T) {
	root := filepath.Join("..", "..")
	r, err := dlq.LoadRegistry(root)
	if err != nil {
		t.Fatal(err)
	}
	svcs, err := topics.LoadServices(root)
	if err != nil {
		t.Fatal(err)
	}
	for _, svc := range svcs.Services {
		if svc.DLQ && !r.Has(svc.Group) {
			t.Errorf("%s dead-letters (dlq: true) but dlq.%s is not in %s", svc.Name, svc.Group, dlq.RegistryPath)
		}
	}
}
