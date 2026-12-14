package streamctl

// streamctl produce: JSON to the Avro a registered writer version writes, into a sandbox only.

import (
	"context"
	"encoding/json"
	"fmt"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hamba/avro/v2"
	"github.com/twmb/franz-go/pkg/kgo"

	avroorders "streamyard/gen/avro/orders"
	"streamyard/pkg/codec"
)

func scParse(t *testing.T, text string) avro.Schema {
	t.Helper()
	s, err := avro.ParseWithCache(text, "", &avro.SchemaCache{})
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func scJSON(t *testing.T, text string) any {
	t.Helper()
	dec := json.NewDecoder(strings.NewReader(text))
	dec.UseNumber()
	var v any
	if err := dec.Decode(&v); err != nil {
		t.Fatal(err)
	}
	return v
}

func TestToAvroFillsDefaultsAndWrapsUnions(t *testing.T) {
	s := scParse(t, scSchemaFile(t, "orders.v2-value", 4))
	got, err := toAvro(s, scJSON(t, `{"order_id": "O-40101", "store_id": "901", "occurred_at": "2026-06-02T08:14:03.250Z",
		"currency": "GBP", "total_minor": 698, "lines": [{"sku": "SKU-DEV11", "qty": 2, "unit_price_minor": 349, "line_total_minor": 698}],
		"fulfilment": "OTHER", "customer_id": "C-90001", "source": {"device_type": "TILL", "device_id": "T901-01"}}`))
	if err != nil {
		t.Fatal(err)
	}
	m := got.(map[string]any)
	if m["occurred_at"] != time.Date(2026, 6, 2, 8, 14, 3, 250e6, time.UTC) {
		t.Errorf("occurred_at %v", m["occurred_at"])
	}
	if m["total_minor"] != int64(698) {
		t.Errorf("total_minor %#v, want an int64 for a long", m["total_minor"])
	}
	lines := m["lines"].([]any)
	if lines[0].(map[string]any)["qty"] != 2 {
		t.Errorf("qty %#v, want an int for an int", lines[0].(map[string]any)["qty"])
	}
	if m["coupon_code"] != nil {
		t.Errorf("coupon_code %v, want its default null", m["coupon_code"])
	}
	if m["delivery_speed"] != "STANDARD" {
		t.Errorf("delivery_speed %v, want its default STANDARD", m["delivery_speed"])
	}
	if c, ok := m["customer_id"].(map[string]any); !ok || c["string"] != "C-90001" {
		t.Errorf("customer_id %#v, want the union's string branch", m["customer_id"])
	}
	src, ok := m["source"].(map[string]any)
	if !ok || len(src) != 1 {
		t.Fatalf("source %#v, want the union's record branch", m["source"])
	}
	for name, v := range src {
		if !strings.HasSuffix(name, "Source") || v.(map[string]any)["device_type"] != "TILL" || v.(map[string]any)["firmware"] != nil {
			t.Errorf("source branch %s: %#v", name, v)
		}
	}
	// What toAvro makes, the codec writes and the generated reader reads.
	value, err := codec.EncodeGeneric(504, scSchemaFile(t, "orders.v2-value", 4), got)
	if err != nil {
		t.Fatal(err)
	}
	o := scDecodeOrder(t, map[int]string{504: scSchemaFile(t, "orders.v2-value", 4)}, value)
	if o.OrderID != "O-40101" || o.Source == nil || o.Source.DeviceID != "T901-01" || o.CustomerID == nil || *o.CustomerID != "C-90001" {
		t.Fatalf("decoded %+v", o)
	}
}

func TestToAvroRefusals(t *testing.T) {
	s := scParse(t, scSchemaFile(t, "orders.v2-value", 4))
	base := `"store_id": "901", "occurred_at": "2026-06-02T08:14:03Z", "currency": "GBP", "total_minor": 698, "lines": [], "fulfilment": "OTHER"`
	for _, tc := range []struct {
		json string
		want string
	}{
		{`{` + base + `}`, "Order.order_id is required"},
		{`{"order_id": 40101, ` + base + `}`, "want a string, got 40101"},
		{`{"order_id": "O-1", "store_id": "901", "occurred_at": "yesterday", "currency": "GBP", "total_minor": 1, "lines": [], "fulfilment": "OTHER"}`, "cannot parse"},
		{`{"order_id": "O-1", "store_id": "901", "occurred_at": "2026-06-02T08:14:03Z", "currency": "GBP", "total_minor": 6.98, "lines": [], "fulfilment": "OTHER"}`, "want a whole number, got 6.98"},
		{`{"order_id": "O-1", "store_id": "901", "occurred_at": "2026-06-02T08:14:03Z", "currency": "GBP", "total_minor": 1, "lines": {}, "fulfilment": "OTHER"}`, "want a list"},
		{`{"order_id": "O-1", "store_id": "901", "occurred_at": "2026-06-02T08:14:03Z", "currency": "GBP", "total_minor": 1, "lines": [], "fulfilment": 2}`, "FulfilmentChannel: want a symbol"},
		{`{"order_id": "O-1", ` + base + `, "source": "till"}`, "fits no branch of the union"},
		{`["O-1"]`, "Order: want an object"},
	} {
		_, err := toAvro(s, scJSON(t, tc.json))
		if err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Errorf("%s: %v, want %q", tc.json, err, tc.want)
		}
	}
}

func TestToAvroTimesAsMillisecondsAndOtherPrimitives(t *testing.T) {
	s := scParse(t, `{"type": "record", "name": "T", "fields": [
		{"name": "at", "type": {"type": "long", "logicalType": "timestamp-millis"}},
		{"name": "ok", "type": "boolean"}, {"name": "raw", "type": "bytes"}, {"name": "ratio", "type": "double"},
		{"name": "counts", "type": {"type": "map", "values": "int"}}]}`)
	got, err := toAvro(s, scJSON(t, `{"at": 1780387200000, "ok": true, "raw": "abc", "ratio": 0.25, "counts": {"a": 1, "b": 2}}`))
	if err != nil {
		t.Fatal(err)
	}
	m := got.(map[string]any)
	if !m["at"].(time.Time).Equal(time.UnixMilli(1780387200000)) || m["ok"] != true || string(m["raw"].([]byte)) != "abc" || m["ratio"] != 0.25 {
		t.Fatalf("%#v", m)
	}
	if w := m["counts"].(map[string]any); w["a"] != 1 || w["b"] != 2 {
		t.Fatalf("counts %#v", m["counts"])
	}
	if _, err := toAvro(s, scJSON(t, `{"at": true, "ok": true, "raw": "", "ratio": 1, "counts": {}}`)); err == nil || !strings.Contains(err.Error(), "want a time") {
		t.Fatalf("%v", err)
	}
	if _, err := toAvro(s, scJSON(t, `{"at": 0, "ok": "yes", "raw": "", "ratio": 1, "counts": {}}`)); err == nil || !strings.Contains(err.Error(), "want true or false") {
		t.Fatalf("%v", err)
	}
}

func scDecodeOrder(t *testing.T, schemas map[int]string, value []byte) avroorders.Order {
	t.Helper()
	r, err := codec.NewReader[avroorders.Order](avroorders.Schema, codec.NewWriters(scSource(schemas)))
	if err != nil {
		t.Fatal(err)
	}
	o, _, err := r.Decode(context.Background(), value)
	if err != nil {
		t.Fatal(err)
	}
	return o
}

type scSource map[int]string

func (s scSource) SchemaByID(_ context.Context, id int) (string, error) {
	if text, ok := s[id]; ok {
		return text, nil
	}
	return "", fmt.Errorf("registry: schema %d not found", id)
}

func TestProduceRefusesTheDeployedTopics(t *testing.T) {
	newSCEnv(t, map[string]int32{"orders.v2": 6})
	code, _, errOut := scRun(t, "produce", "orders.v2", "--schema-version", "4", `{"order_id": "DEV-O-40001"}`)
	if code != 1 || errOut != "produce: refusing to write to the deployed topics; give --namespace (a sandbox)\n" {
		t.Fatalf("exit %d, %q", code, errOut)
	}
}

func TestProduceRefusesATopicWithoutAContract(t *testing.T) {
	newSCEnv(t, nil)
	t.Setenv("SY_NAMESPACE", "sbx1")
	code, _, errOut := scRun(t, "produce", "orders.v9", "--schema-version", "1", `{}`)
	if code != 1 || errOut != "produce: orders.v9 is not an Avro topic of topics.yaml\n" {
		t.Fatalf("exit %d, %q", code, errOut)
	}
}

func TestProduceRefusesAVersionTheRegistryDoesNotHave(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"sbx1.orders.v2": 6})
	e.reg.registerFile(t, "orders.v2-value", 1, 501)
	t.Setenv("SY_NAMESPACE", "")
	code, _, errOut := scRun(t, "produce", "--namespace", "sbx1", "orders.v2", "--schema-version", "4", `{}`)
	if code != 1 || !strings.HasPrefix(errOut, "produce: orders.v2-value version 4: registry: Version 4 not found.") {
		t.Fatalf("exit %d, %q", code, errOut)
	}
}

// A fixture file produced into a sandbox: one record per line, keyed by the topic's key field,
// written with the sandbox subject's version (falling back to production's subject, whose ids are
// global), readable by the generated reader.
func TestProduceAFixtureFileIntoASandbox(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"sbx1.orders.v2": 6})
	for v := 1; v <= 4; v++ {
		e.reg.registerFile(t, "orders.v2-value", v, 500+v)
	}
	t.Setenv("SY_NAMESPACE", "")
	file := filepath.Join(scRepoRoot, "dev", "fixtures", "orders.v2", "v4-placed.jsonl")
	code, out, errOut := scRun(t, "produce", "--namespace", "sbx1", "orders.v2", "--schema-version", "4", "@"+file)
	if code != 0 {
		t.Fatalf("exit %d: %s", code, errOut)
	}
	lines := scLines(out)
	if len(lines) != 8 {
		t.Fatalf("output:\n%s", out)
	}
	for _, l := range lines {
		if !strings.HasPrefix(l, "produced sbx1.orders.v2/") || !strings.HasSuffix(l, " (schema 504)") {
			t.Errorf("line %q", l)
		}
	}
	schemas := map[int]string{}
	for v := 1; v <= 4; v++ {
		schemas[500+v] = scSchemaFile(t, "orders.v2-value", v)
	}
	var ids []string
	for p := int32(0); p < 6; p++ {
		for _, rec := range e.Records(t, "sbx1.orders.v2", p) {
			if string(rec.Key) != "901" {
				t.Errorf("key %q, want the store id", rec.Key)
			}
			ids = append(ids, scDecodeOrder(t, schemas, rec.Value).OrderID)
		}
	}
	if strings.Join(ids, ",") != "DEV-O-40001,DEV-O-40002,DEV-O-40003,DEV-O-40004,DEV-O-40005,DEV-O-40006,DEV-O-40007,DEV-O-40008" {
		t.Fatalf("orders on the topic: %v (one store: one partition, in file order)", ids)
	}
	// An older writer version, given as a path without @.
	file = filepath.Join(scRepoRoot, "dev", "fixtures", "orders.v2", "v2-older-writer.jsonl")
	code, out, errOut = scRun(t, "produce", "--namespace", "sbx1", "orders.v2", "--schema-version", "2", file)
	if code != 0 || strings.Count(out, "(schema 502)") != 2 {
		t.Fatalf("exit %d: %s %s", code, out, errOut)
	}
}

// --key overrides the topic's key field; the value is written with the version given. (The
// --partition flag is not covered: see GROWTH-LOG, stream 2, base bugs.)
func TestProduceWithAKey(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"sbx2.payments.v1": 6})
	e.reg.registerFile(t, "payments.v1-value", 1, 211)
	t.Setenv("SY_NAMESPACE", "sbx2")
	code, out, errOut := scRun(t, "produce", "payments.v1", "--schema-version", "1", "--key", "O-40999",
		`[{"payment_id": "P-40999", "order_id": "O-40999", "amount_minor": 100, "currency": "GBP", "method": "CASH", "status": "CAPTURED", "occurred_at": "2026-06-02T12:00:00Z"}]`)
	if code != 0 || !strings.HasPrefix(out, "produced sbx2.payments.v1/") || !strings.HasSuffix(out, "@0 (schema 211)\n") {
		t.Fatalf("exit %d: %q %q", code, out, errOut)
	}
	var recs []*kgo.Record
	for p := int32(0); p < 6; p++ {
		recs = append(recs, e.Records(t, "sbx2.payments.v1", p)...)
	}
	if len(recs) != 1 || string(recs[0].Key) != "O-40999" {
		t.Fatalf("records %+v", recs)
	}
	id, _, err := codec.Split(recs[0].Value)
	if err != nil || id != 211 {
		t.Fatalf("writer id %d %v", id, err)
	}
}
