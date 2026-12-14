//go:build integration

package orders_test

// The development fixtures of orders.v2 (dev/fixtures/README.md) against the sink's own rules and
// the development store directory (db/seed/dev.sql), as a sandbox holds them after `streamctl dev
// seed`: the orders meant to land are valid and land, every invalid one is refused as invalid.

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	avroorders "streamyard/gen/avro/orders"
	"streamyard/internal/orders"
	"streamyard/pkg/codec"
)

// fixtureOrder is an orders.v2 fixture line as JSON.
type fixtureOrder struct {
	OrderID    string    `json:"order_id"`
	StoreID    string    `json:"store_id"`
	OccurredAt time.Time `json:"occurred_at"`
	Currency   string    `json:"currency"`
	TotalMinor int64     `json:"total_minor"`
	Lines      []struct {
		SKU            string `json:"sku"`
		Qty            int32  `json:"qty"`
		UnitPriceMinor int64  `json:"unit_price_minor"`
		LineTotalMinor int64  `json:"line_total_minor"`
	} `json:"lines"`
	Fulfilment    string  `json:"fulfilment"`
	CustomerID    *string `json:"customer_id"`
	DeliverySpeed string  `json:"delivery_speed"`
	Source        *struct {
		DeviceType string `json:"device_type"`
		DeviceID   string `json:"device_id"`
	} `json:"source"`
}

func (f fixtureOrder) order() avroorders.Order {
	o := avroorders.Order{OrderID: f.OrderID, StoreID: f.StoreID, OccurredAt: f.OccurredAt, Currency: f.Currency,
		TotalMinor: f.TotalMinor, Fulfilment: avroorders.FulfilmentChannel(f.Fulfilment), CustomerID: f.CustomerID,
		DeliverySpeed: avroorders.DeliverySpeed(f.DeliverySpeed)}
	for _, l := range f.Lines {
		o.Lines = append(o.Lines, avroorders.OrderLine{SKU: l.SKU, Qty: l.Qty, UnitPriceMinor: l.UnitPriceMinor, LineTotalMinor: l.LineTotalMinor})
	}
	if f.Source != nil {
		o.Source = &avroorders.Source{DeviceType: avroorders.DeviceType(f.Source.DeviceType), DeviceID: f.Source.DeviceID}
	}
	return o
}

func readFixtures(t *testing.T, name string) []fixtureOrder {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(repoRoot, "dev", "fixtures", "orders.v2", name))
	if err != nil {
		t.Fatal(err)
	}
	var out []fixtureOrder
	dec := json.NewDecoder(strings.NewReader(string(data)))
	for dec.More() {
		var f fixtureOrder
		if err := dec.Decode(&f); err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		out = append(out, f)
	}
	return out
}

func TestTheOrderFixturesAgainstTheDevelopmentStores(t *testing.T) {
	pool := newTestDB(t)
	dev, err := os.ReadFile(filepath.Join(repoRoot, "db", "seed", "dev.sql"))
	if err != nil {
		t.Fatal(err)
	}
	exec(t, pool, string(dev))
	dir := directory(t, pool)
	ctx := context.Background()
	landed := 0
	for _, name := range []string{"v4-placed.jsonl", "v2-older-writer.jsonl"} {
		for i, f := range readFixtures(t, name) {
			row := orders.FromDecoded(codec.DecodedOrder{Order: f.order(), Meta: codec.Meta{WriterID: 900}}, 0, int64(i))
			if err := orders.Validate(row, dir); err != nil {
				t.Errorf("%s %s: %v", name, f.OrderID, err)
				continue
			}
			if err := orders.Upsert(ctx, pool, row); err != nil {
				t.Fatalf("%s %s: %v", name, f.OrderID, err)
			}
			landed++
		}
	}
	if landed != 10 {
		t.Errorf("%d fixture orders landed, want the README's 8 + 2", landed)
	}
	got, err := orders.Get(ctx, pool, "DEV-O-40007")
	if err != nil || len(got.Lines) != 4 || got.GrossMinor != 7343 {
		t.Fatalf("DEV-O-40007: %+v %v", got, err)
	}
	older, err := orders.Get(ctx, pool, "DEV-O-40022")
	if err != nil || older.DeliverySpeed != "STANDARD" || older.DeviceType != nil {
		t.Fatalf("an order of the older writer: %+v %v", older, err)
	}
	invalid := readFixtures(t, "v4-invalid.jsonl")
	if len(invalid) != 5 {
		t.Fatalf("%d invalid fixtures, want 5", len(invalid))
	}
	for _, f := range invalid {
		row := orders.FromDecoded(codec.DecodedOrder{Order: f.order(), Meta: codec.Meta{WriterID: 900}}, 0, 0)
		if err := orders.Validate(row, dir); !errors.Is(err, orders.ErrInvalid) {
			t.Errorf("%s: %v, want it refused as invalid", f.OrderID, err)
		}
	}
}
