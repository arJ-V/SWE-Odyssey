package orders_test

// FromDecoded is the one place an orders.v2 record becomes a row: sy-orders lands it, sy-daily
// counts it, and verify-sink's orders projector recomputes it. These tests pin the mapping of the
// fields every writer version has (channels, delivery speed, the device that took the order, the
// lines and the record's provenance). Validate needs the store directory, which is loaded from
// Postgres: its tests are in store_integration_test.go.

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"
	"time"

	avroorders "streamyard/gen/avro/orders"
	"streamyard/internal/orders"
	"streamyard/pkg/codec"
)

// anOrder is a two-line order of store 207, placed at 14:05 in Berlin summer time.
func anOrder() avroorders.Order {
	berlin := time.FixedZone("CEST", 2*60*60)
	customer := "C-77120"
	return avroorders.Order{
		OrderID:    "O-41001",
		StoreID:    "207",
		OccurredAt: time.Date(2026, 6, 9, 14, 5, 7, 250e6, berlin),
		Currency:   "EUR",
		TotalMinor: 2847,
		Lines: []avroorders.OrderLine{
			{SKU: "SKU-20411", Qty: 2, UnitPriceMinor: 999, LineTotalMinor: 1998},
			{SKU: "SKU-31877", Qty: 1, UnitPriceMinor: 849, LineTotalMinor: 849},
		},
		Fulfilment:    avroorders.FulfilmentChannelHomeDelivery,
		CustomerID:    &customer,
		DeliverySpeed: avroorders.DeliverySpeedExpress,
	}
}

func decoded(o avroorders.Order, writer int) codec.DecodedOrder {
	return codec.DecodedOrder{Order: o, Meta: codec.Meta{WriterID: writer}}
}

func TestFromDecodedCopiesTheOrder(t *testing.T) {
	r := orders.FromDecoded(decoded(anOrder(), 7), 3, 81234)
	if r.OrderID != "O-41001" || r.StoreID != "207" || r.Currency != "EUR" || r.GrossMinor != 2847 {
		t.Fatalf("row: %+v", r)
	}
	if r.Status != "placed" {
		t.Errorf("status %q, want placed", r.Status)
	}
	if r.Source != orders.SourceAvro {
		t.Errorf("source %q, want %q", r.Source, orders.SourceAvro)
	}
	if r.Fulfilment != "HOME_DELIVERY" || r.DeliverySpeed != "EXPRESS" {
		t.Errorf("fulfilment %q, delivery speed %q", r.Fulfilment, r.DeliverySpeed)
	}
	if r.CustomerID == nil || *r.CustomerID != "C-77120" {
		t.Errorf("customer %v", r.CustomerID)
	}
	if r.CancelledAt != nil {
		t.Errorf("a placed order has no cancellation time: %v", r.CancelledAt)
	}
}

// placed_at is the payload's occurred_at, as an instant in UTC (ADR 0004): never the broker's
// timestamp, never the zone the producer wrote it in.
func TestFromDecodedPlacesTheOrderAtItsEventTimeInUTC(t *testing.T) {
	o := anOrder()
	r := orders.FromDecoded(decoded(o, 7), 0, 0)
	want := time.Date(2026, 6, 9, 12, 5, 7, 250e6, time.UTC)
	if !r.PlacedAt.Equal(want) {
		t.Fatalf("placed_at %s, want %s", r.PlacedAt, want)
	}
	if r.PlacedAt.Location() != time.UTC {
		t.Errorf("placed_at is in %s, want UTC", r.PlacedAt.Location())
	}
}

func TestFromDecodedRecordsWhereTheRowCameFrom(t *testing.T) {
	r := orders.FromDecoded(decoded(anOrder(), 12), 4, 99001)
	if r.SrcPartition == nil || *r.SrcPartition != 4 {
		t.Errorf("src_partition %v, want 4", r.SrcPartition)
	}
	if r.SrcOffset == nil || *r.SrcOffset != 99001 {
		t.Errorf("src_offset %v, want 99001", r.SrcOffset)
	}
	if r.SchemaID == nil || *r.SchemaID != 12 {
		t.Errorf("schema_id %v, want the writer schema id 12", r.SchemaID)
	}
}

// Each row gets its own provenance values: two rows mapped one after the other must not share
// the pointers (the sink keeps rows of a batch alive at once).
func TestFromDecodedProvenanceIsNotShared(t *testing.T) {
	a := orders.FromDecoded(decoded(anOrder(), 5), 1, 10)
	b := orders.FromDecoded(decoded(anOrder(), 6), 2, 20)
	*a.SrcPartition, *a.SrcOffset, *a.SchemaID = 9, 90, 99
	if *b.SrcPartition != 2 || *b.SrcOffset != 20 || *b.SchemaID != 6 {
		t.Fatalf("second row changed with the first: partition %d offset %d schema %d", *b.SrcPartition, *b.SrcOffset, *b.SchemaID)
	}
}

func TestFromDecodedKeepsEveryFulfilmentChannel(t *testing.T) {
	for _, ch := range []avroorders.FulfilmentChannel{
		avroorders.FulfilmentChannelHomeDelivery,
		avroorders.FulfilmentChannelStorePickup,
		avroorders.FulfilmentChannelLocker,
		avroorders.FulfilmentChannelOther,
	} {
		o := anOrder()
		o.Fulfilment = ch
		if got := orders.FromDecoded(decoded(o, 1), 0, 0).Fulfilment; got != string(ch) {
			t.Errorf("channel %s mapped to %q", ch, got)
		}
	}
}

// A row never has an empty delivery speed: an order that carries none is STANDARD, the field's
// default in the contract.
func TestFromDecodedDefaultsAnEmptyDeliverySpeedToStandard(t *testing.T) {
	o := anOrder()
	o.DeliverySpeed = ""
	if got := orders.FromDecoded(decoded(o, 1), 0, 0).DeliverySpeed; got != "STANDARD" {
		t.Fatalf("delivery speed %q, want STANDARD", got)
	}
	for _, s := range []avroorders.DeliverySpeed{avroorders.DeliverySpeedStandard, avroorders.DeliverySpeedExpress, avroorders.DeliverySpeedOther} {
		o.DeliverySpeed = s
		if got := orders.FromDecoded(decoded(o, 1), 0, 0).DeliverySpeed; got != string(s) {
			t.Errorf("delivery speed %s mapped to %q", s, got)
		}
	}
}

func TestFromDecodedWithoutASourceHasNoDevice(t *testing.T) {
	r := orders.FromDecoded(decoded(anOrder(), 1), 0, 0)
	if r.DeviceType != nil || r.DeviceID != nil || r.Firmware != nil {
		t.Fatalf("device %v/%v/%v, want none", r.DeviceType, r.DeviceID, r.Firmware)
	}
}

func TestFromDecodedCopiesTheDevice(t *testing.T) {
	build := "build-a1f3"
	for _, tc := range []struct {
		typ      avroorders.DeviceType
		id       string
		firmware *string
	}{
		{avroorders.DeviceTypeTill, "T207-01", nil},
		{avroorders.DeviceTypeKiosk, "K207-03", &build},
		{avroorders.DeviceTypeWeb, "web", nil},
		{avroorders.DeviceTypeApp, "app-android", nil},
	} {
		o := anOrder()
		o.Source = &avroorders.Source{DeviceType: tc.typ, DeviceID: tc.id, Firmware: tc.firmware}
		r := orders.FromDecoded(decoded(o, 1), 0, 0)
		if r.DeviceType == nil || *r.DeviceType != string(tc.typ) {
			t.Errorf("%s: device type %v", tc.typ, r.DeviceType)
		}
		if r.DeviceID == nil || *r.DeviceID != tc.id {
			t.Errorf("%s: device id %v", tc.typ, r.DeviceID)
		}
		switch {
		case tc.firmware == nil && r.Firmware != nil:
			t.Errorf("%s: firmware %q, want none", tc.typ, *r.Firmware)
		case tc.firmware != nil && (r.Firmware == nil || *r.Firmware != *tc.firmware):
			t.Errorf("%s: firmware %v, want %q", tc.typ, r.Firmware, *tc.firmware)
		}
	}
}

func TestFromDecodedNumbersTheLinesFromOne(t *testing.T) {
	o := anOrder()
	o.Lines = append(o.Lines, avroorders.OrderLine{SKU: "SKU-55210", Qty: 3, UnitPriceMinor: 120, LineTotalMinor: 360})
	o.TotalMinor += 360
	r := orders.FromDecoded(decoded(o, 1), 0, 0)
	want := []orders.Line{
		{LineNo: 1, SKU: "SKU-20411", Qty: 2, UnitPriceMinor: 999, LineTotalMinor: 1998},
		{LineNo: 2, SKU: "SKU-31877", Qty: 1, UnitPriceMinor: 849, LineTotalMinor: 849},
		{LineNo: 3, SKU: "SKU-55210", Qty: 3, UnitPriceMinor: 120, LineTotalMinor: 360},
	}
	if len(r.Lines) != len(want) {
		t.Fatalf("%d lines, want %d", len(r.Lines), len(want))
	}
	for i := range want {
		if r.Lines[i] != want[i] {
			t.Errorf("line %d: %+v, want %+v", i+1, r.Lines[i], want[i])
		}
	}
}

// The line total is the producer's (after line discounts): FromDecoded never recomputes it from
// the quantity and unit price. Validate compares the order's total with the sum of these.
func TestFromDecodedKeepsTheProducersLineTotals(t *testing.T) {
	o := anOrder()
	o.Lines[0].LineTotalMinor = 1798 // 2 x 9.99 with 2.00 off the line
	r := orders.FromDecoded(decoded(o, 1), 0, 0)
	if r.Lines[0].LineTotalMinor != 1798 {
		t.Fatalf("line total %d, want the producer's 1798", r.Lines[0].LineTotalMinor)
	}
}

func TestFromDecodedOfAnOrderWithoutLines(t *testing.T) {
	o := anOrder()
	o.Lines = nil
	if r := orders.FromDecoded(decoded(o, 1), 0, 0); len(r.Lines) != 0 {
		t.Fatalf("lines %+v, want none", r.Lines)
	}
}

// The read API serialises rows as they are (GET /v1/orders/{id}, docs/api.md): the provenance
// columns stay internal, times are RFC 3339 in UTC.
func TestRowJSON(t *testing.T) {
	r := orders.FromDecoded(decoded(anOrder(), 7), 3, 81234)
	data, err := json.Marshal(r)
	if err != nil {
		t.Fatal(err)
	}
	var m map[string]any
	if err := json.Unmarshal(data, &m); err != nil {
		t.Fatal(err)
	}
	for _, k := range []string{"order_id", "store_id", "placed_at", "currency", "gross_minor", "fulfilment",
		"delivery_speed", "customer_id", "status", "source", "device_type", "device_id", "lines"} {
		if _, ok := m[k]; !ok {
			t.Errorf("JSON has no %q: %s", k, data)
		}
	}
	for _, k := range []string{"SrcPartition", "src_partition", "SrcOffset", "src_offset", "SchemaID", "schema_id"} {
		if _, ok := m[k]; ok {
			t.Errorf("JSON exposes %q: %s", k, data)
		}
	}
	if _, ok := m["cancelled_at"]; ok {
		t.Errorf("a placed order's JSON has cancelled_at: %s", data)
	}
	if m["placed_at"] != "2026-06-09T12:05:07.25Z" {
		t.Errorf("placed_at %v", m["placed_at"])
	}
	lines, _ := m["lines"].([]any)
	if len(lines) != 2 {
		t.Fatalf("lines %v", m["lines"])
	}
	first, _ := lines[0].(map[string]any)
	for _, k := range []string{"line_no", "sku", "qty", "unit_price_minor", "line_total_minor"} {
		if _, ok := first[k]; !ok {
			t.Errorf("line JSON has no %q: %v", k, first)
		}
	}
}

func TestErrorsWrapTheirSentinels(t *testing.T) {
	if err := fmt.Errorf("%w: unknown store %q", orders.ErrInvalid, "919"); !errors.Is(err, orders.ErrInvalid) {
		t.Fatal("wrapped ErrInvalid not recognised")
	}
	if errors.Is(orders.ErrNotFound, orders.ErrInvalid) || errors.Is(orders.ErrInvalid, orders.ErrNotFound) {
		t.Fatal("not found and invalid must stay apart: one is retried, the other dead-lettered")
	}
}
