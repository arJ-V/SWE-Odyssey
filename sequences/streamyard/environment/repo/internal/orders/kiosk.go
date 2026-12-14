package orders

import (
	"context"
	"time"

	"streamyard/internal/kiosk"
)

// LandKiosk applies a kiosk JSON message to the orders tables: a placement lands the order and its lines with
// source kiosk-json; a cancellation marks the order cancelled.
func LandKiosk(ctx context.Context, db DB, m kiosk.Message, zone *time.Location) error {
	at, err := m.When(zone)
	if err != nil {
		return err
	}
	if m.Type == kiosk.Cancelled {
		return Cancel(ctx, db, m.OrderID, at)
	}
	lines, err := m.Lines()
	if err != nil {
		return err
	}
	total, err := m.TotalMinor(lines)
	if err != nil {
		return err
	}
	kioskType, kioskID := "KIOSK", m.Kiosk
	row := Row{
		OrderID: m.OrderID, StoreID: m.Store, PlacedAt: at, Currency: m.Currency, GrossMinor: total,
		Fulfilment: "OTHER", DeliverySpeed: "STANDARD", Status: "placed", Source: SourceKioskJSON,
		DeviceType: &kioskType, DeviceID: &kioskID,
	}
	if m.Coupon != "" {
		c := m.Coupon
		row.CouponCode = &c
	}
	for i, l := range lines {
		row.Lines = append(row.Lines, Line{LineNo: i + 1, SKU: l.SKU, Qty: l.Qty,
			UnitPriceMinor: l.UnitPriceMinor, LineTotalMinor: l.LineTotalMinor})
	}
	return Upsert(ctx, db, row)
}
