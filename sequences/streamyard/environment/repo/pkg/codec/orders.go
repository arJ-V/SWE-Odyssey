package codec

import (
	"context"
	"fmt"
	"time"

	avroorders "streamyard/gen/avro/orders"
	"streamyard/internal/kiosk"
)

// ZoneFunc returns the time zone of a store (pkg/stores).
type ZoneFunc func(storeID string) (*time.Location, error)

// OrderDecoder decodes values of orders.v2. A value without the wire-format header is read as a
// kiosk JSON message (the format the kiosks used before they moved to the Avro contract); a
// cancellation is reported through Cancelled.
type OrderDecoder struct {
	avro  *Reader[avroorders.Order]
	zones ZoneFunc
}

// DecodedOrder is an order with how it was read.
type DecodedOrder struct {
	Order     avroorders.Order
	Meta      Meta
	KioskJSON bool
	Cancelled bool
}

// NewOrderDecoder returns the decoder of orders.v2.
func NewOrderDecoder(writers *Writers, zones ZoneFunc) (*OrderDecoder, error) {
	r, err := NewReader[avroorders.Order](avroorders.Schema, writers)
	if err != nil {
		return nil, err
	}
	return &OrderDecoder{avro: r, zones: zones}, nil
}

// Decode decodes one value.
func (d *OrderDecoder) Decode(ctx context.Context, value []byte) (DecodedOrder, error) {
	if len(value) > 0 && value[0] != Magic && d.zones != nil {
		return d.kioskJSON(value)
	}
	o, meta, err := d.avro.Decode(ctx, value)
	return DecodedOrder{Order: o, Meta: meta}, err
}

func (d *OrderDecoder) kioskJSON(value []byte) (DecodedOrder, error) {
	m, err := kiosk.Parse(value)
	if err != nil {
		return DecodedOrder{}, &DecodeError{Stage: "kiosk json", Err: err}
	}
	zone, err := d.zones(m.Store)
	if err != nil {
		return DecodedOrder{}, &DecodeError{Stage: "kiosk json", Err: err}
	}
	at, err := m.When(zone)
	if err != nil {
		return DecodedOrder{}, &DecodeError{Stage: "kiosk json", Err: err}
	}
	out := DecodedOrder{KioskJSON: true, Cancelled: m.Type == kiosk.Cancelled}
	out.Order = avroorders.Order{
		OrderID: m.OrderID, StoreID: m.Store, OccurredAt: at, Currency: m.Currency,
		Fulfilment: avroorders.FulfilmentChannelOther, DeliverySpeed: avroorders.DeliverySpeedStandard,
		Source: &avroorders.Source{DeviceType: avroorders.DeviceTypeKiosk, DeviceID: m.Kiosk},
	}
	if out.Cancelled {
		return out, nil
	}
	lines, err := m.Lines()
	if err != nil {
		return DecodedOrder{}, &DecodeError{Stage: "kiosk json", Err: err}
	}
	total, err := m.TotalMinor(lines)
	if err != nil {
		return DecodedOrder{}, &DecodeError{Stage: "kiosk json", Err: err}
	}
	out.Order.TotalMinor = total
	for _, l := range lines {
		out.Order.Lines = append(out.Order.Lines, avroorders.OrderLine{SKU: l.SKU, Qty: int32(l.Qty),
			UnitPriceMinor: l.UnitPriceMinor, LineTotalMinor: l.LineTotalMinor})
	}
	if m.Coupon != "" {
		c := m.Coupon
		out.Order.CouponCode = &c
	}
	return out, nil
}

// Describe renders a decode failure for logs and tools.
func Describe(err error) string {
	if err == nil {
		return ""
	}
	return fmt.Sprint(err)
}
