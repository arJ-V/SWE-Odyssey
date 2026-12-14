package orders

import (
	"errors"
	"fmt"

	avroorders "streamyard/gen/avro/orders"
	"streamyard/pkg/codec"
	"streamyard/pkg/stores"
)

// ErrInvalid is an order that decodes but cannot be landed as it is: the dead-letter reason
// invalid (ADR 0003).
var ErrInvalid = errors.New("invalid order")

// Sources of a row.
const (
	SourceAvro      = "avro"
	SourceKioskJSON = "kiosk-json"
)

// FromDecoded maps a decoded order to its row.
func FromDecoded(d codec.DecodedOrder, partition int32, offset int64) Row {
	o := d.Order
	r := Row{
		OrderID:       o.OrderID,
		StoreID:       o.StoreID,
		PlacedAt:      o.OccurredAt.UTC(),
		Currency:      o.Currency,
		GrossMinor:    o.TotalMinor,
		Fulfilment:    string(o.Fulfilment),
		DeliverySpeed: string(o.DeliverySpeed),
		CouponCode:    o.CouponCode,
		CustomerID:    o.CustomerID,
		Status:        "placed",
		Source:        SourceAvro,
		SrcPartition:  &partition,
		SrcOffset:     &offset,
	}
	if r.DeliverySpeed == "" {
		r.DeliverySpeed = string(avroorders.DeliverySpeedStandard)
	}
	if d.KioskJSON {
		r.Source = SourceKioskJSON
	} else {
		id := int32(d.Meta.WriterID)
		r.SchemaID = &id
	}
	if s := o.Source; s != nil {
		dt := string(s.DeviceType)
		r.DeviceType = &dt
		did := s.DeviceID
		r.DeviceID = &did
		r.Firmware = s.Firmware
	}
	for i, l := range o.Lines {
		r.Lines = append(r.Lines, Line{LineNo: i + 1, SKU: l.SKU, Qty: int(l.Qty),
			UnitPriceMinor: l.UnitPriceMinor, LineTotalMinor: l.LineTotalMinor})
	}
	return r
}

// Validate checks a row against the contract's rules and the directory: a known store in its own
// currency, at least one line, positive quantities, a non-negative total equal to its lines.
func Validate(r Row, dir *stores.Directory) error {
	store, ok := dir.Store(r.StoreID)
	if !ok {
		return fmt.Errorf("%w: unknown store %q", ErrInvalid, r.StoreID)
	}
	if r.Currency != store.Currency {
		return fmt.Errorf("%w: currency %s at store %s (which takes %s)", ErrInvalid, r.Currency, r.StoreID, store.Currency)
	}
	if len(r.Lines) == 0 {
		return fmt.Errorf("%w: no lines", ErrInvalid)
	}
	if r.GrossMinor < 0 {
		return fmt.Errorf("%w: negative total %d", ErrInvalid, r.GrossMinor)
	}
	var sum int64
	for _, l := range r.Lines {
		if l.Qty <= 0 {
			return fmt.Errorf("%w: line %d has quantity %d", ErrInvalid, l.LineNo, l.Qty)
		}
		sum += l.LineTotalMinor
	}
	if sum != r.GrossMinor {
		return fmt.Errorf("%w: total %d is not the sum of its lines (%d)", ErrInvalid, r.GrossMinor, sum)
	}
	return nil
}
