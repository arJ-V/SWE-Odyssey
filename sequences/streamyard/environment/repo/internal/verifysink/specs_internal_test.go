package verifysink

// The specs verify-sink ships (specs/*.yaml) and the projectors they name, checked against the
// repository's declarations: a spec whose topic, group or projector does not exist would only fail
// when someone runs it during an incident. Also the projectors of the payments and refunds sinks,
// fed records encoded with the contracts' own schema files.

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	avropayments "streamyard/gen/avro/payments"
	avrorefunds "streamyard/gen/avro/refunds"
	"streamyard/pkg/codec"
	"streamyard/pkg/topics"
)

const vsRepoRoot = "../.."

func TestSpecNamesAreSortedFileNames(t *testing.T) {
	names, err := Names()
	if err != nil {
		t.Fatal(err)
	}
	if len(names) == 0 {
		t.Fatal("no specs")
	}
	if !sort.StringsAreSorted(names) {
		t.Errorf("names %v are not sorted", names)
	}
	files, err := filepath.Glob("specs/*.yaml")
	if err != nil {
		t.Fatal(err)
	}
	if len(files) != len(names) {
		t.Errorf("%d files in specs/, %d names: %v", len(files), len(names), names)
	}
	for _, base := range []string{"orders", "payments", "refunds"} {
		if i := sort.SearchStrings(names, base); i == len(names) || names[i] != base {
			t.Errorf("no spec %q among %v", base, names)
		}
	}
}

// Every spec names a declared topic, a group that consumes it (deploy/services.yaml), a
// registered projector and the columns its query returns after the key.
func TestEverySpecIsWhole(t *testing.T) {
	cat, err := topics.Load(vsRepoRoot)
	if err != nil {
		t.Fatal(err)
	}
	svcs, err := topics.LoadServices(vsRepoRoot)
	if err != nil {
		t.Fatal(err)
	}
	names, err := Names()
	if err != nil {
		t.Fatal(err)
	}
	for _, name := range names {
		s, err := LoadSpec(name)
		if err != nil {
			t.Errorf("%s: %v", name, err)
			continue
		}
		if s.Name != name {
			t.Errorf("specs/%s.yaml is named %q", name, s.Name)
		}
		if s.Doc == "" {
			t.Errorf("%s: no doc (verify-sink prints nothing else about what a spec compares)", name)
		}
		if _, ok := cat.Lookup(s.Topic); !ok {
			t.Errorf("%s: topic %q is not in topics/topics.yaml", name, s.Topic)
		}
		if cat.IsRetired(s.Topic) {
			t.Errorf("%s: topic %q is retired", name, s.Topic)
		}
		if _, ok := projectors[s.Projector]; !ok {
			t.Errorf("%s: no projector %q registered", name, s.Projector)
		}
		if len(s.Columns) == 0 {
			t.Errorf("%s: no columns to compare", name)
		}
		if !strings.Contains(s.Query, "$1") {
			t.Errorf("%s: the query does not take the keys ($1)", name)
		}
		if s.Group == "" {
			continue
		}
		consumes := false
		for _, svc := range svcs.Services {
			if svc.Group != s.Group {
				continue
			}
			for _, tp := range svc.Topics {
				consumes = consumes || tp == s.Topic
			}
		}
		if !consumes {
			t.Errorf("%s: no service of deploy/services.yaml consumes %s in group %s", name, s.Topic, s.Group)
		}
	}
}

func TestLoadSpecOfAnUnknownNameListsTheSpecs(t *testing.T) {
	_, err := LoadSpec("no-such-sink")
	if err == nil {
		t.Fatal("loaded a spec that does not exist")
	}
	for _, want := range []string{`no spec "no-such-sink"`, "orders", "payments", "refunds"} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("%q does not mention %q", err, want)
		}
	}
}

// Values are compared as text: the projector's and the table's must render alike.
func TestText(t *testing.T) {
	at := time.Date(2026, 6, 9, 14, 5, 7, 123e6, time.FixedZone("CEST", 2*3600))
	for _, tc := range []struct {
		in   any
		want string
	}{
		{nil, "null"},
		{at, "2026-06-09T12:05:07.123Z"},
		{at.UTC(), "2026-06-09T12:05:07.123Z"},
		{time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC), "2026-06-09T12:00:00Z"},
		{[]byte("P-40071"), "P-40071"},
		{int64(4599), "4599"},
		{int32(-3), "-3"},
		{"CAPTURED", "CAPTURED"},
		{true, "true"},
	} {
		if got := Text(tc.in); got != tc.want {
			t.Errorf("Text(%#v) = %q, want %q", tc.in, got, tc.want)
		}
	}
	if fmt.Sprint(int64(4599)) != Text(int64(4599)) {
		t.Error("projectors render numbers with fmt.Sprint; Text must agree")
	}
}

func TestResultOK(t *testing.T) {
	if !(&Result{Records: 10, Expected: 4, Matched: 4}).OK() {
		t.Error("a full match is not OK")
	}
	for _, r := range []*Result{{Missing: []string{"a"}}, {Differ: []string{"b (status: table x, topic y)"}}, {Extra: []string{"c"}}} {
		if r.OK() {
			t.Errorf("%+v is OK", r)
		}
	}
}

// vsSchemas is a registry by id over the repository's schema files.
type vsSchemas map[int]string

func (s vsSchemas) SchemaByID(_ context.Context, id int) (string, error) {
	if text, ok := s[id]; ok {
		return text, nil
	}
	return "", fmt.Errorf("schema %d not found", id)
}

func vsSchemaFile(t *testing.T, subject string, version int) string {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(vsRepoRoot, "schemas", subject, fmt.Sprintf("v%d.avsc", version)))
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

func vsEncode[T any](t *testing.T, reg vsSchemas, id int, v T) []byte {
	t.Helper()
	w, err := codec.NewWriter[T](id, reg[id])
	if err != nil {
		t.Fatal(err)
	}
	b, err := w.Encode(v)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func vsProject(t *testing.T, projector string, reg vsSchemas, values ...[]byte) map[string]Row {
	t.Helper()
	mk, ok := projectors[projector]
	if !ok {
		t.Fatalf("no projector %s", projector)
	}
	p := mk()
	env := &Env{Writers: codec.NewWriters(reg)}
	exp := map[string]Row{}
	for i, v := range values {
		if err := p.Apply(context.Background(), env, &kgo.Record{Partition: 0, Offset: int64(i), Value: v}, exp); err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
	}
	return exp
}

func TestThePaymentsProjectorKeepsTheLatestEventOfEachPayment(t *testing.T) {
	reg := vsSchemas{204: vsSchemaFile(t, "payments.v1-value", 4)}
	at := time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)
	ev := func(id string, status avropayments.PaymentStatus, minute int, amount int64) []byte {
		return vsEncode(t, reg, 204, avropayments.Payment{PaymentID: id, OrderID: "O-40201", AmountMinor: amount, Currency: "EUR",
			Method: avropayments.PaymentMethodCard, Status: status, OccurredAt: at.Add(time.Duration(minute) * time.Minute)})
	}
	exp := vsProject(t, "payments", reg,
		ev("P-40201", avropayments.PaymentStatusAuthorised, 0, 1250),
		ev("P-40201", avropayments.PaymentStatusCaptured, 2, 1250),
		ev("P-40201", avropayments.PaymentStatusAuthorised, 1, 1250), // older, arrives late
		ev("P-40202", avropayments.PaymentStatusDeclined, 0, 800),
		ev("P-40203", avropayments.PaymentStatusAuthorised, 0, 0), // invalid: the sink dead-letters it
		[]byte("not a payment"),
	)
	if len(exp) != 2 {
		t.Fatalf("expected rows %v", exp)
	}
	if got := exp["P-40201"]; got["status"] != "CAPTURED" || got["amount_minor"] != "1250" || got["order_id"] != "O-40201" {
		t.Errorf("P-40201: %v", got)
	}
	if got := exp["P-40202"]; got["status"] != "DECLINED" {
		t.Errorf("P-40202: %v", got)
	}
}

func TestTheRefundsProjectorExpectsEveryRefundOnce(t *testing.T) {
	reg := vsSchemas{203: vsSchemaFile(t, "refunds.v1-value", 3), 201: vsSchemaFile(t, "refunds.v1-value", 1)}
	at := time.Date(2026, 6, 9, 15, 0, 0, 0, time.UTC)
	r1 := avrorefunds.Refund{RefundID: "R-40211", OrderID: "O-40211", AmountMinor: 500, Currency: "EUR", ReasonCode: "DAMAGED", CreatedAt: at}
	r2 := avrorefunds.Refund{RefundID: "R-40212", OrderID: "O-40212", AmountMinor: 900, Currency: "GBP", ReasonCode: "LATE", CreatedAt: at}
	v1, err := codec.EncodeGeneric(201, reg[201], map[string]any{"refund_id": "R-40213", "order_id": "O-40213",
		"amount_minor": int64(75), "currency": "EUR", "reason_code": "OTHER", "created_at": at})
	if err != nil {
		t.Fatal(err)
	}
	exp := vsProject(t, "refunds", reg, vsEncode(t, reg, 203, r1), vsEncode(t, reg, 203, r2), vsEncode(t, reg, 203, r1), v1,
		codec.Join(299, []byte{1, 2, 3}))
	if len(exp) != 3 {
		t.Fatalf("expected rows %v", exp)
	}
	for id, want := range map[string]Row{
		"R-40211": {"order_id": "O-40211", "amount_minor": "500", "copies": "1"},
		"R-40212": {"order_id": "O-40212", "amount_minor": "900", "copies": "1"},
		"R-40213": {"order_id": "O-40213", "amount_minor": "75", "copies": "1"},
	} {
		got := exp[id]
		for k, v := range want {
			if got[k] != v {
				t.Errorf("%s %s: %q, want %q", id, k, got[k], v)
			}
		}
	}
}
