package refunds_test

import (
	"encoding/json"
	"testing"
	"time"

	avrorefunds "streamyard/gen/avro/refunds"
	"streamyard/internal/refunds"
)

// A refund event becomes a row as it is: created_at in UTC, the optional note and initiator kept
// as given (nil stays nil, so the API shows null rather than an empty string).
func TestFromAvro(t *testing.T) {
	note, by := "parcel crushed in transit", "cs-agent-114"
	paris := time.FixedZone("CEST", 2*3600)
	r := refunds.FromAvro(avrorefunds.Refund{RefundID: "R-40701", OrderID: "O-40701", AmountMinor: 1299, Currency: "EUR",
		ReasonCode: "DAMAGED", CreatedAt: time.Date(2026, 6, 9, 16, 30, 0, 0, paris), Note: &note, InitiatedBy: &by})
	if r.RefundID != "R-40701" || r.OrderID != "O-40701" || r.AmountMinor != 1299 || r.Currency != "EUR" || r.ReasonCode != "DAMAGED" {
		t.Fatalf("row %+v", r)
	}
	if !r.CreatedAt.Equal(time.Date(2026, 6, 9, 14, 30, 0, 0, time.UTC)) || r.CreatedAt.Location() != time.UTC {
		t.Errorf("created_at %s", r.CreatedAt)
	}
	if r.Note == nil || *r.Note != note || r.InitiatedBy == nil || *r.InitiatedBy != by {
		t.Errorf("note %v initiated_by %v", r.Note, r.InitiatedBy)
	}
	bare := refunds.FromAvro(avrorefunds.Refund{RefundID: "R-40702", OrderID: "O-40702", AmountMinor: 5, Currency: "GBP",
		ReasonCode: "OTHER", CreatedAt: time.Date(2026, 6, 9, 0, 0, 0, 0, time.UTC)})
	data, err := json.Marshal(bare)
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	if err := json.Unmarshal(data, &m); err != nil {
		t.Fatal(err)
	}
	if v, ok := m["note"]; !ok || v != nil {
		t.Errorf("note in JSON: %v (present %v), want null", v, ok)
	}
	if m["created_at"] != "2026-06-09T00:00:00Z" || m["amount_minor"] != float64(5) {
		t.Errorf("JSON %s", data)
	}
}
