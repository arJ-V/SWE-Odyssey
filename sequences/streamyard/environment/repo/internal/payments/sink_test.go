package payments_test

// sy-payments' sink without a database: validation, what Handle makes of a record before it
// writes (a payment that cannot be landed is a permanent error with the reason invalid; a value
// that cannot be decoded, or a registry that cannot be reached, is not the sink's to classify),
// and the sink under the runner on an in-memory cluster, where invalid payments become letters on
// dlq.payments-sink. The writes themselves are in sink_integration_test.go.

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	avropayments "streamyard/gen/avro/payments"
	"streamyard/internal/payments"
	"streamyard/pkg/codec"
	"streamyard/pkg/consume"
	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/dlq"
	"streamyard/pkg/topics"
)

const repoRoot = "../.."

// schemas is a registry by id: a codec.SchemaSource over files of schemas/.
type schemas map[int]string

func (s schemas) SchemaByID(_ context.Context, id int) (string, error) {
	text, ok := s[id]
	if !ok {
		return "", fmt.Errorf("registry: schema %d not found (HTTP 404, code 40403)", id)
	}
	return text, nil
}

// outage is a registry that cannot be reached.
type outage struct{}

func (outage) SchemaByID(context.Context, int) (string, error) {
	return "", errors.New("registry GET /schemas/ids/101: dial tcp: connection refused")
}

func schemaFile(t testing.TB, subject string, version int) string {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(repoRoot, "schemas", subject, fmt.Sprintf("v%d.avsc", version)))
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

// Writer schema ids of the test registry: payments.v1-value v1..v4 as 101..104.
func testRegistry(t testing.TB) schemas {
	s := schemas{}
	for v := 1; v <= 4; v++ {
		s[100+v] = schemaFile(t, "payments.v1-value", v)
	}
	return s
}

func reader(t testing.TB, src codec.SchemaSource) *codec.Reader[avropayments.Payment] {
	t.Helper()
	r, err := codec.NewReader[avropayments.Payment](avropayments.Schema, codec.NewWriters(src))
	if err != nil {
		t.Fatal(err)
	}
	return r
}

var currencies = map[string]bool{"EUR": true, "GBP": true}

func aPayment() avropayments.Payment {
	psp := "psp_8KQ2Z1"
	return avropayments.Payment{
		PaymentID: "P-40071", OrderID: "O-40071", AmountMinor: 4599, Currency: "EUR",
		Method: avropayments.PaymentMethodCard, Status: avropayments.PaymentStatusAuthorised,
		OccurredAt: time.Date(2026, 6, 9, 12, 0, 3, 0, time.UTC), PSPReference: &psp,
	}
}

func encode(t testing.TB, reg schemas, id int, p avropayments.Payment) []byte {
	t.Helper()
	w, err := codec.NewWriter[avropayments.Payment](id, reg[id])
	if err != nil {
		t.Fatal(err)
	}
	v, err := w.Encode(p)
	if err != nil {
		t.Fatal(err)
	}
	return v
}

func TestValidate(t *testing.T) {
	if err := payments.Validate(aPayment(), currencies); err != nil {
		t.Fatalf("a valid payment: %v", err)
	}
	for _, tc := range []struct {
		name string
		edit func(p *avropayments.Payment)
		want string
	}{
		{"no payment id", func(p *avropayments.Payment) { p.PaymentID = "" }, "payment without ids"},
		{"no order id", func(p *avropayments.Payment) { p.OrderID = "" }, "payment without ids"},
		{"zero amount", func(p *avropayments.Payment) { p.AmountMinor = 0 }, "payment P-40071: amount 0"},
		{"negative amount", func(p *avropayments.Payment) { p.AmountMinor = -4599 }, "amount -4599"},
		{"unknown currency", func(p *avropayments.Payment) { p.Currency = "USD" }, `unknown currency "USD"`},
		{"lower-case currency", func(p *avropayments.Payment) { p.Currency = "eur" }, `unknown currency "eur"`},
	} {
		p := aPayment()
		tc.edit(&p)
		err := payments.Validate(p, currencies)
		if err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Errorf("%s: %v, want %q", tc.name, err, tc.want)
		}
	}
}

// Every status is a payment event the sink lands: a declined or voided payment is not invalid.
func TestValidateAcceptsEveryStatusAndMethod(t *testing.T) {
	for _, st := range []avropayments.PaymentStatus{avropayments.PaymentStatusAuthorised, avropayments.PaymentStatusCaptured,
		avropayments.PaymentStatusDeclined, avropayments.PaymentStatusVoided} {
		for _, m := range []avropayments.PaymentMethod{avropayments.PaymentMethodCard, avropayments.PaymentMethodWallet,
			avropayments.PaymentMethodVoucher, avropayments.PaymentMethodCash, avropayments.PaymentMethodOther} {
			p := aPayment()
			p.Status, p.Method = st, m
			if err := payments.Validate(p, currencies); err != nil {
				t.Errorf("%s by %s: %v", st, m, err)
			}
		}
	}
}

func TestHandleMakesAnInvalidPaymentPermanent(t *testing.T) {
	reg := testRegistry(t)
	sink := &payments.Sink{Reader: reader(t, reg), Currencies: currencies} // no pool: nothing may be written
	p := aPayment()
	p.AmountMinor = 0
	err := sink.Handle(context.Background(), &kgo.Record{Topic: "payments.v1", Value: encode(t, reg, 104, p)})
	pe, ok := consume.AsPermanent(err)
	if !ok {
		t.Fatalf("%v, want a permanent error", err)
	}
	if pe.Reason != dlq.ReasonInvalid {
		t.Fatalf("reason %q, want %q", pe.Reason, dlq.ReasonInvalid)
	}
	if !strings.Contains(err.Error(), "P-40071") {
		t.Errorf("the letter's error should name the payment: %v", err)
	}
}

// Older writers decode through the v4 reader with the newer fields' defaults, and are validated
// like any other: the reader, not the writer, decides what the sink sees.
func TestHandleReadsEveryWriterVersion(t *testing.T) {
	reg := testRegistry(t)
	sink := &payments.Sink{Reader: reader(t, reg), Currencies: currencies}
	for v := 1; v <= 4; v++ {
		p := aPayment()
		p.Currency = "CHF"
		w, err := codec.NewWriter[map[string]any](100+v, reg[100+v])
		if err != nil {
			t.Fatal(err)
		}
		value, err := w.Encode(genericPayment(p, v))
		if err != nil {
			t.Fatalf("v%d: %v", v, err)
		}
		err = sink.Handle(context.Background(), &kgo.Record{Value: value})
		if pe, ok := consume.AsPermanent(err); !ok || !strings.Contains(pe.Error(), `unknown currency "CHF"`) {
			t.Errorf("writer v%d: %v, want the payment decoded and refused for its currency", v, err)
		}
	}
}

// genericPayment is a payment as a writer of version v writes it (unions in their generic form,
// as streamctl produce builds them).
func genericPayment(p avropayments.Payment, v int) map[string]any {
	m := map[string]any{
		"payment_id": p.PaymentID, "order_id": p.OrderID, "amount_minor": p.AmountMinor, "currency": p.Currency,
		"method": string(p.Method), "status": string(p.Status), "occurred_at": p.OccurredAt,
	}
	optional := func(s *string) any {
		if s == nil {
			return nil
		}
		return map[string]any{"string": *s}
	}
	if v >= 2 {
		m["psp_reference"] = optional(p.PSPReference)
	}
	if v >= 3 {
		m["card_scheme"] = optional(p.CardScheme)
	}
	if v >= 4 {
		m["three_ds"] = p.ThreeDS
	}
	return m
}

func TestHandleLeavesDecodeErrorsToTheRunner(t *testing.T) {
	reg := testRegistry(t)
	sink := &payments.Sink{Reader: reader(t, reg), Currencies: currencies}
	value := encode(t, reg, 104, aPayment())
	for name, v := range map[string][]byte{
		"short body":     value[:len(value)-6],
		"no magic byte":  []byte(`{"payment_id":"P-40071"}`),
		"unknown writer": codec.Join(199, value[codec.HeaderLen:]),
	} {
		err := sink.Handle(context.Background(), &kgo.Record{Value: v})
		if err == nil {
			t.Errorf("%s: landed", name)
			continue
		}
		if _, ok := consume.AsPermanent(err); ok {
			t.Errorf("%s: the sink classified a decode failure itself: %v", name, err)
		}
		if name != "unknown writer" && !codec.IsDecodeError(err) {
			t.Errorf("%s: %v, want a decode error", name, err)
		}
	}
}

func TestHandleDuringARegistryOutageIsTransient(t *testing.T) {
	reg := testRegistry(t)
	sink := &payments.Sink{Reader: reader(t, outage{}), Currencies: currencies}
	err := sink.Handle(context.Background(), &kgo.Record{Value: encode(t, reg, 104, aPayment())})
	if err == nil {
		t.Fatal("landed without a writer schema")
	}
	if _, ok := consume.AsPermanent(err); ok || codec.IsDecodeError(err) {
		t.Fatalf("%v: an outage must be retried, never dead-lettered", err)
	}
}

// Under the runner, as sy-payments runs it (its entry in deploy/services.yaml): invalid payments
// are dead-lettered to dlq.payments-sink with envelope v2 and the group moves past them.
func TestInvalidPaymentsAreDeadLettered(t *testing.T) {
	svcs, err := topics.LoadServices(repoRoot)
	if err != nil {
		t.Fatal(err)
	}
	svc, ok := svcs.Lookup("sy-payments")
	if !ok || len(svc.Topics) != 1 || !svc.DLQ {
		t.Fatalf("sy-payments in deploy/services.yaml: %+v", svc)
	}
	reg, err := dlq.LoadRegistry(repoRoot)
	if err != nil {
		t.Fatal(err)
	}
	if !reg.Has(svc.Group) {
		t.Fatalf("%s's dead-letter topic is not in deploy/dlq.yaml", svc.Group)
	}
	topic := svc.Topics[0]
	c := consumetest.New(t, map[string]int32{topic: 2})
	schemaReg := testRegistry(t)
	bad := []avropayments.Payment{aPayment(), aPayment(), aPayment()}
	bad[0].PaymentID, bad[0].AmountMinor = "P-40081", 0
	bad[1].PaymentID, bad[1].Currency = "P-40082", "USD"
	bad[2].PaymentID, bad[2].OrderID = "P-40083", ""
	for i, p := range bad {
		c.Produce(t, topic, int32(i%2), []byte(p.OrderID), encode(t, schemaReg, 104, p))
	}
	sink := &payments.Sink{Reader: reader(t, schemaReg), Currencies: currencies}
	stop := c.Start(t, consume.Config{Service: svc.Name, Group: svc.Group, Topics: svc.Topics,
		DLQ: c.DLQ(t, svc.Group, svc.Name), CommitInterval: 100 * time.Millisecond}, sink.Handle)
	defer stop()
	letters := c.WaitLetters(t, svc.Group, 3, 10*time.Second)
	c.WaitCommitted(t, svc.Group, topic, map[int32]int64{0: 2, 1: 1}, 10*time.Second)
	seen := map[string]bool{}
	for _, l := range letters {
		if l.Envelope != 2 || l.Reason != dlq.ReasonInvalid || l.Consumer != svc.Name || l.OriginTopic != topic {
			t.Errorf("letter %+v", l)
		}
		for _, p := range bad {
			if strings.Contains(l.Error, p.PaymentID) || (p.PaymentID == "P-40083" && strings.Contains(l.Error, "without ids")) {
				seen[p.PaymentID] = true
			}
		}
	}
	if len(seen) != 3 {
		t.Fatalf("letters name %v, want all three payments", seen)
	}
}
