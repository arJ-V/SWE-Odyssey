package main

import (
	"fmt"
	"math"
	"math/rand/v2"
	"sort"
	"strings"
	"time"

	"github.com/hamba/avro/v2"

	"sytools/bundle"
)

// ---- refunds.v1 -------------------------------------------------------------------------------

type avroRefund struct {
	RefundID    string    `avro:"refund_id"`
	OrderID     string    `avro:"order_id"`
	AmountMinor int64     `avro:"amount_minor"`
	Currency    string    `avro:"currency"`
	ReasonCode  string    `avro:"reason_code"`
	CreatedAt   time.Time `avro:"created_at"`
	Note        *string   `avro:"note"`
	InitiatedBy *string   `avro:"initiated_by"`
}

// Refund is one refund event.
type Refund struct {
	ID, OrderID, Currency, Reason string
	Amount                        int64
	Created, Broker               time.Time
	Writer                        int
	Note, By                      *string
	Partition                     int32
	Offset                        int64
	Legit                         bool // one of the nine equal partial refunds
}

var reasons = []string{"DAMAGED", "NOT_AS_DESCRIBED", "LATE", "MISSING_ITEM", "CHANGED_MIND", "PRICE_MATCH", "GOODWILL", "SUBSTITUTION"}

func refundWriter(t time.Time) int {
	switch {
	case t.Before(time.Date(2026, 10, 15, 0, 0, 0, 0, time.UTC)):
		return idRefundsV1
	case t.Before(time.Date(2026, 11, 10, 0, 0, 0, 0, time.UTC)):
		return idRefundsV2
	}
	return idRefundsV3
}

func makeRefunds(rng *rand.Rand, sales []*Sale) []*Refund {
	var orders []*Sale
	var o88231 *Sale
	for _, s := range sales {
		if s.Channel != "" && !s.JSON && !s.Invalid && !s.Truncated && s.CancelOf == nil {
			orders = append(orders, s)
			if s.ID == "O-88231" {
				o88231 = s
			}
		}
	}
	refundIDs := newIDs(rng, "R-", 100000, 999999, 551902)
	var out []*Refund
	mk := func(o *Sale, amount int64, created time.Time) *Refund {
		r := &Refund{ID: refundIDs.next(), OrderID: o.ID, Currency: o.Store.Currency, Reason: pick(rng, reasons), Amount: amount,
			Created: created.Truncate(time.Millisecond), Broker: created.Add(time.Duration(100+rng.IntN(900)) * time.Millisecond)}
		r.Writer = refundWriter(r.Created)
		if r.Writer != idRefundsV1 && rng.IntN(6) == 0 {
			r.Note = ptr(pick(rng, []string{"customer called", "photo received", "courier confirmed loss", "store manager approved"}))
		}
		if r.Writer == idRefundsV3 && rng.IntN(2) == 0 {
			r.By = ptr(fmt.Sprintf("cs-agent-%02d", 1+rng.IntN(40)))
		}
		out = append(out, r)
		return r
	}
	// Nine pairs of equal partial refunds in the same second: two of the same item.
	pairs := 0
	for _, o := range orders {
		if pairs == 9 {
			break
		}
		if o.True.Month() != 10 || rng.IntN(40) != 0 {
			continue
		}
		for _, l := range o.Lines {
			if l.Qty >= 2 {
				t := o.True.Add(time.Duration(26+rng.IntN(200)) * time.Hour).Truncate(time.Second)
				a := mk(o, l.Unit, t.Add(120*time.Millisecond))
				b := mk(o, l.Unit, t.Add(610*time.Millisecond))
				a.Reason, b.Reason, a.Legit, b.Legit = "DAMAGED", "DAMAGED", true, true
				pairs++
				break
			}
		}
	}
	// R-551902 on O-88231, refunded in full on the 19th of November.
	r := mk(o88231, o88231.Total, time.Date(2026, 11, 19, 10, 12, 44, 381e6, time.UTC))
	r.ID, r.Reason = "R-551902", "LATE"
	for len(out) < 18000 {
		o := orders[rng.IntN(len(orders))]
		created := o.True.Add(time.Duration(1+rng.IntN(20*24)) * time.Hour).Add(time.Duration(rng.IntN(3600)) * time.Second)
		if !created.Before(snapshot.Add(-time.Hour)) {
			continue
		}
		amount := o.Total
		if len(o.Lines) > 1 && rng.IntN(2) == 0 {
			amount = o.Lines[rng.IntN(len(o.Lines))].Total
		}
		mk(o, amount, created)
	}
	return out
}

func refundsStream(refunds []*Refund, schemas map[int]avro.Schema) (*stream, error) {
	st := newStream("refunds.v1", 3, false)
	var items []timed
	for _, r := range refunds {
		r := r
		body, err := avro.Marshal(schemas[r.Writer], avroRefund{r.ID, r.OrderID, r.Amount, r.Currency, r.Reason, r.Created, r.Note, r.By})
		if err != nil {
			return nil, err
		}
		items = append(items, timed{part: partitionOf(r.OrderID, 3), broker: r.Broker, tie: r.ID,
			rec:   bundle.Rec{Key: []byte(r.OrderID), Value: wire(r.Writer, body), TS: r.Broker.UnixMilli()},
			place: func(p int32, off int64) { r.Partition, r.Offset = p, off }})
	}
	st.fill(items)
	return st, nil
}

// refundDuplicates are the rows two consumers wrote twice when a rebalance moved a partition in
// the middle of a batch (November, after the second replica): the last n refunds before each
// moment on one partition.
func refundDuplicates(refunds []*Refund) []*Refund {
	var r551902 *Refund
	byPart := map[int32][]*Refund{}
	for _, r := range refunds {
		byPart[r.Partition] = append(byPart[r.Partition], r)
		if r.ID == "R-551902" {
			r551902 = r
		}
	}
	for p := range byPart {
		sort.Slice(byPart[p], func(i, j int) bool { return byPart[p][i].Offset < byPart[p][j].Offset })
	}
	incidents := []struct {
		part int32
		at   time.Time
		n    int
	}{
		{0, time.Date(2026, 11, 4, 9, 30, 0, 0, time.UTC), 31},
		{2, time.Date(2026, 11, 11, 14, 5, 0, 0, time.UTC), 42},
		{r551902.Partition, r551902.Broker.Add(20 * time.Second), 38},
		{1, time.Date(2026, 11, 25, 16, 40, 0, 0, time.UTC), 35},
	}
	var dups []*Refund
	for _, inc := range incidents {
		recs := byPart[inc.part]
		i := sort.Search(len(recs), func(i int) bool { return !recs[i].Broker.Before(inc.at) })
		n := 0
		for j := i - 1; j >= 0 && n < inc.n; j-- {
			if recs[j].Legit {
				continue
			}
			dups = append(dups, recs[j])
			n++
		}
	}
	return dups
}

// ---- payments.v1 ------------------------------------------------------------------------------

type avroPayment struct {
	PaymentID    string    `avro:"payment_id"`
	OrderID      string    `avro:"order_id"`
	AmountMinor  int64     `avro:"amount_minor"`
	Currency     string    `avro:"currency"`
	Method       string    `avro:"method"`
	Status       string    `avro:"status"`
	OccurredAt   time.Time `avro:"occurred_at"`
	PSPReference *string   `avro:"psp_reference"`
	CardScheme   *string   `avro:"card_scheme"`
	ThreeDS      bool      `avro:"three_ds"`
}

// Payment is one payment event.
type Payment struct {
	avroPayment
	Broker    time.Time
	Writer    int
	Bad       bool // payments-sink dead-letters it
	Partition int32
	Offset    int64
}

var paymentsFrom = time.Date(2026, 9, 20, 0, 0, 0, 0, time.UTC)

func paymentWriter(t time.Time) int {
	switch {
	case t.Before(time.Date(2026, 9, 26, 0, 0, 0, 0, time.UTC)):
		return idPaymentsV1
	case t.Before(time.Date(2026, 10, 9, 0, 0, 0, 0, time.UTC)):
		return idPaymentsV2
	case t.Before(time.Date(2026, 10, 25, 0, 0, 0, 0, time.UTC)):
		return idPaymentsV3
	}
	return idPaymentsV4
}

func makePayments(rng *rand.Rand, sales []*Sale, stores []*Store, orderIDs *ids) []*Payment {
	var out []*Payment
	pay := func(orderID, channel, currency string, amount int64, t time.Time) *Payment {
		p := &Payment{}
		p.PaymentID = fmt.Sprintf("pay_%010x", rng.Uint64()&0xffffffffff)
		p.OrderID, p.AmountMinor, p.Currency = orderID, amount, currency
		switch channel {
		case "TILL":
			p.Method = pick(rng, []string{"CARD", "CARD", "CARD", "CARD", "CASH"})
		case "KIOSK":
			p.Method = "CARD"
		default:
			p.Method = pick(rng, []string{"CARD", "CARD", "CARD", "CARD", "WALLET"})
		}
		p.Status = "CAPTURED"
		if rng.IntN(100) < 3 {
			p.Status = "DECLINED"
		}
		p.OccurredAt = t.Add(time.Duration(500+rng.IntN(4500)) * time.Millisecond).Truncate(time.Millisecond)
		p.Broker = p.OccurredAt.Add(time.Duration(50+rng.IntN(600)) * time.Millisecond)
		p.Writer = paymentWriter(p.OccurredAt)
		if p.Writer != idPaymentsV1 && p.Method != "CASH" {
			p.PSPReference = ptr(fmt.Sprintf("psp_%012x", rng.Uint64()&0xffffffffffff))
		}
		if (p.Writer == idPaymentsV3 || p.Writer == idPaymentsV4) && p.Method == "CARD" {
			p.CardScheme = ptr(pick(rng, []string{"VISA", "VISA", "MASTERCARD", "AMEX"}))
		}
		if p.Writer == idPaymentsV4 && channel != "TILL" && p.Method == "CARD" {
			p.ThreeDS = rng.IntN(3) != 0
		}
		out = append(out, p)
		return p
	}
	// The ten days before orders.v2: orders of the old topic.
	for t := paymentsFrom; t.Before(start); t = t.Add(time.Duration(9+rng.IntN(25)) * time.Second) {
		s := stores[rng.IntN(len(stores))]
		pay(orderIDs.next(), pick(rng, []string{"TILL", "WEB", "APP"}), s.Currency, int64(300+rng.IntN(9000)), t)
	}
	for _, s := range sales {
		if s.CancelOf != nil || s.Invalid || s.Truncated || s.Malformed {
			continue
		}
		pay(s.ID, s.Channel, s.Store.Currency, s.Total, s.True)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Broker.Before(out[j].Broker) })
	// 25 that payments-sink dead-letters: an amount of zero, or a currency we do not take. The
	// first six came before the dead-letter envelope moved to sy-* headers (2026-09-22).
	var bad []*Payment
	for m := 0; m < 6; m++ {
		bad = append(bad, out[1+m*900])
	}
	for m := 0; m < 19; m++ {
		bad = append(bad, out[len(out)/10+m*(len(out)*8/10)/19])
	}
	for i, p := range bad {
		p.Bad = true
		if i%2 == 0 {
			p.AmountMinor = 0
		} else {
			p.Currency = "SEK"
		}
	}
	return out
}

func paymentsStream(payments []*Payment, schemas map[int]avro.Schema) (*stream, error) {
	st := newStream("payments.v1", 6, false)
	var items []timed
	for _, p := range payments {
		p := p
		body, err := avro.Marshal(schemas[p.Writer], p.avroPayment)
		if err != nil {
			return nil, err
		}
		items = append(items, timed{part: partitionOf(p.OrderID, 6), broker: p.Broker, tie: p.PaymentID,
			rec:   bundle.Rec{Key: []byte(p.OrderID), Value: wire(p.Writer, body), TS: p.Broker.UnixMilli()},
			place: func(part int32, off int64) { p.Partition, p.Offset = part, off }})
	}
	st.fill(items)
	return st, nil
}

// ---- shipments.v1 (the WMS's topic) -----------------------------------------------------------

type avroShipment struct {
	ShipmentID   string    `avro:"shipment_id"`
	OrderID      string    `avro:"order_id"`
	Warehouse    string    `avro:"warehouse"`
	Status       string    `avro:"status"`
	Carrier      string    `avro:"carrier"`
	Weight       int32     `avro:"weight"`
	EventSeq     int32     `avro:"event_seq"`
	OccurredAt   time.Time `avro:"occurred_at"`
	Measured     *measured `avro:"measured"`
	ServiceLevel *string   `avro:"service_level"`
}

// measured is wms.shipments.Measured (v2 and later): the parcel's weight as the warehouse's scales
// report it.
type measured struct {
	Value float64 `avro:"value"`
	Unit  string  `avro:"unit"`
}

// scaleUnit is the unit a warehouse's scales report in from v2 on: Leipzig's in grams, the
// others in kilograms. v2 zeroes weight (int grams), so a reader of weight lands 0.
func scaleUnit(warehouse string) string {
	if warehouse == "LEJ2" {
		return "G"
	}
	return "KG"
}

// Shipment is one shipment and its events.
type Shipment struct {
	ID, OrderID, Warehouse, Carrier string
	Grams                           int32
	Service                         *string
	Events                          []*ShipEvent
}

// ShipEvent is one event of a shipment.
type ShipEvent struct {
	Ship     *Shipment
	Status   string
	Seq      int32
	Occurred time.Time
	Broker   time.Time
	Writer   int
	Resend   bool
}

var (
	shipV2From = time.Date(2026, 10, 20, 9, 0, 0, 0, time.UTC)
	shipV3From = time.Date(2026, 11, 9, 10, 0, 0, 0, time.UTC)
	resendAt   = time.Date(2026, 11, 3, 14, 0, 0, 0, time.UTC)
)

func shipWriter(t time.Time) int {
	switch {
	case t.Before(shipV2From):
		return idShipmentsV1
	case t.Before(shipV3From):
		return idShipmentsV2
	}
	return idShipmentsV3
}

func warehouseOf(s *Store) string {
	switch s.Country {
	case "IE":
		return "DUB1"
	case "DE":
		return "LEJ2"
	case "NL":
		return "RTM1"
	}
	if s.North {
		return "MAN1"
	}
	return "BHX1"
}

var carriers = map[string][]string{
	"MAN1": {"DPD", "Evri", "Royal Mail"}, "BHX1": {"DPD", "Evri", "Royal Mail"}, "DUB1": {"An Post", "DPD"},
	"LEJ2": {"DHL", "Hermes"}, "RTM1": {"PostNL", "DHL"},
}

func makeShipments(rng *rand.Rand, sales []*Sale) []*Shipment {
	shipIDs := newIDs(rng, "SH-", 2000000, 2999999, 2041877)
	var out []*Shipment
	statuses := []string{"CREATED", "PICKED", "DISPATCHED", "DELIVERED"}
	for _, s := range sales {
		if s.JSON || s.Invalid || s.Truncated || (s.Channel != "WEB" && s.Channel != "APP") {
			continue
		}
		if s.Fulfil != "HOME_DELIVERY" && s.Fulfil != "LOCKER" {
			continue
		}
		named := s.ID == "O-91302"
		if !named && rng.IntN(1000) >= 370 {
			continue
		}
		sh := &Shipment{ID: shipIDs.next(), OrderID: s.ID, Warehouse: warehouseOf(s.Store)}
		sh.Carrier = pick(rng, carriers[sh.Warehouse])
		if rng.IntN(100) < 6 {
			sh.Grams = int32(35 + rng.IntN(61))
		} else {
			sh.Grams = int32(math.Min(25000, math.Max(200, math.Exp(rng.NormFloat64()*0.9+7.2))))
		}
		if rng.IntN(5) != 0 {
			sh.Service = ptr(pick(rng, []string{"standard", "next_day"}))
		}
		gaps := []time.Duration{
			time.Duration(5+rng.IntN(55)) * time.Minute,
			time.Duration(2*60+rng.IntN(18*60)) * time.Minute,
			time.Duration(60+rng.IntN(9*60)) * time.Minute,
			time.Duration(18*60+rng.IntN(54*60)) * time.Minute,
		}
		t := s.True
		for i, st := range statuses {
			t = t.Add(gaps[i])
			if named {
				t = []time.Time{time.Date(2026, 10, 20, 7, 40, 12, 0, time.UTC), time.Date(2026, 10, 20, 8, 55, 3, 0, time.UTC),
					time.Date(2026, 10, 21, 6, 30, 48, 0, time.UTC), time.Date(2026, 10, 22, 11, 15, 20, 0, time.UTC)}[i]
			}
			if !t.Before(snapshot.Add(-time.Minute)) {
				break
			}
			ev := &ShipEvent{Ship: sh, Status: st, Seq: int32(i + 1), Occurred: t.Truncate(time.Millisecond),
				Broker: t.Add(time.Duration(200+rng.IntN(2800)) * time.Millisecond)}
			ev.Writer = shipWriter(ev.Occurred)
			sh.Events = append(sh.Events, ev)
		}
		if named {
			sh.ID, sh.Grams, sh.Carrier, sh.Warehouse = "SH-2041877", 2400, "DPD", "MAN1"
		}
		if len(sh.Events) > 0 {
			out = append(out, sh)
		}
	}
	return out
}

// resend: on the 3rd of November the WMS sent 1,906 events again (same shipment and event_seq,
// new offsets): 214 of them DISPATCHED events of shipments already delivered.
func resend(rng *rand.Rand, ships []*Shipment) []*ShipEvent {
	var regress, latest []*ShipEvent
	window := resendAt.Add(-6 * 24 * time.Hour)
	for _, sh := range ships {
		var last *ShipEvent
		for _, ev := range sh.Events {
			if ev.Broker.Before(resendAt) {
				last = ev
			}
		}
		if last == nil || last.Occurred.Before(window) || sh.ID == "SH-2041877" {
			continue
		}
		if last.Status == "DELIVERED" && rng.IntN(3) == 0 {
			regress = append(regress, sh.Events[2])
		} else {
			latest = append(latest, last)
		}
	}
	if len(regress) < 214 || len(latest) < 1692 {
		panic(fmt.Sprintf("resend: only %d delivered and %d other candidates", len(regress), len(latest)))
	}
	rng.Shuffle(len(regress), func(i, j int) { regress[i], regress[j] = regress[j], regress[i] })
	rng.Shuffle(len(latest), func(i, j int) { latest[i], latest[j] = latest[j], latest[i] })
	picked := append(append([]*ShipEvent{}, regress[:214]...), latest[:1692]...)
	sort.Slice(picked, func(i, j int) bool { return picked[i].Occurred.Before(picked[j].Occurred) })
	var out []*ShipEvent
	for i, ev := range picked {
		c := *ev
		c.Resend = true
		c.Broker = resendAt.Add(time.Duration(i*600+rng.IntN(500)) * time.Millisecond)
		c.Writer = idShipmentsV2
		out = append(out, &c)
	}
	return out
}

func shipmentsStream(ships []*Shipment, resent []*ShipEvent, schemas map[int]avro.Schema) (*stream, error) {
	st := newStream("shipments.v1", 8, false)
	var items []timed
	add := func(ev *ShipEvent) error {
		sh := ev.Ship
		v := avroShipment{ShipmentID: sh.ID, OrderID: sh.OrderID, Warehouse: sh.Warehouse, Status: ev.Status, Carrier: sh.Carrier,
			EventSeq: ev.Seq, OccurredAt: ev.Occurred}
		switch ev.Writer {
		case idShipmentsV1:
			v.Weight = sh.Grams
		default:
			m := &measured{Value: float64(sh.Grams) / 1000, Unit: scaleUnit(sh.Warehouse)}
			if m.Unit == "G" {
				m.Value = float64(sh.Grams)
			}
			v.Measured = m
			if ev.Writer == idShipmentsV3 {
				v.ServiceLevel = sh.Service
			}
		}
		body, err := avro.Marshal(schemas[ev.Writer], v)
		if err != nil {
			return err
		}
		items = append(items, timed{part: partitionOf(sh.ID, 8), broker: ev.Broker, tie: fmt.Sprintf("%s/%d/%v", sh.ID, ev.Seq, ev.Resend),
			rec: bundle.Rec{Key: []byte(sh.ID), Value: wire(ev.Writer, body), TS: ev.Broker.UnixMilli()}})
		return nil
	}
	for _, sh := range ships {
		for _, ev := range sh.Events {
			if err := add(ev); err != nil {
				return nil, err
			}
		}
	}
	for _, ev := range resent {
		if err := add(ev); err != nil {
			return nil, err
		}
	}
	st.fill(items)
	return st, nil
}

// ---- inventory.state (the stock service's compacted topic) ------------------------------------

type avroStock struct {
	SKU       string    `avro:"sku"`
	StockCode string    `avro:"stock_code"`
	OnHand    int32     `avro:"on_hand"`
	AsOf      time.Time `avro:"as_of"`
	Reserved  int32     `avro:"reserved"`
}

// StockKey is one key of inventory.state as seeded (already compacted).
type StockKey struct {
	Code, SKU string
	Level     *avroStock // nil: a retained tombstone
	Broker    time.Time
	Kind      string // live, slow, stale-dublin, reissued, withdrawn-dublin, withdrawn
}

var (
	inventoryV2From = time.Date(2026, 10, 26, 0, 0, 0, 0, time.UTC)
	codeMove        = time.Date(2026, 10, 1, 0, 0, 0, 0, time.UTC)
)

func makeInventory(rng *rand.Rand) []*StockKey {
	skus := newIDs(rng, "SKU-", 10000, 99999)
	var out []*StockKey
	level := func(code, sku string, asOf time.Time, kind string) *StockKey {
		st := &avroStock{SKU: sku, StockCode: code, OnHand: int32(rng.IntN(400)), AsOf: asOf.Truncate(time.Millisecond)}
		if !asOf.Before(inventoryV2From) {
			st.Reserved = int32(rng.IntN(int(st.OnHand)/4 + 1))
		}
		k := &StockKey{Code: code, SKU: sku, Level: st, Broker: asOf.Add(time.Duration(300+rng.IntN(5000)) * time.Millisecond), Kind: kind}
		out = append(out, k)
		return k
	}
	recent := func() time.Time {
		return codeMove.Add(time.Duration(rng.Int64N(int64(snapshot.Add(-time.Hour).Sub(codeMove)))))
	}
	old := func() time.Time {
		from := time.Date(2026, 8, 3, 0, 0, 0, 0, time.UTC)
		return from.Add(time.Duration(rng.Int64N(int64(time.Date(2026, 9, 28, 0, 0, 0, 0, time.UTC).Sub(from)))))
	}
	tomb := func(code, sku string, at time.Time, kind string) {
		out = append(out, &StockKey{Code: code, SKU: sku, Broker: at, Kind: kind})
	}
	for _, w := range []struct {
		code      string
		live, old int
		gone      int
	}{{"W02", 1900, 200, 120}, {"W07", 1560, 140, 80}, {"W05", 1500, 0, 60}, {"W03", 1412, 0, 40}} {
		for i := 0; i < w.live; i++ {
			level(w.code, skus.next(), recent(), "live")
		}
		for i := 0; i < w.old; i++ {
			level(w.code, skus.next(), old(), "slow")
		}
		for i := 0; i < w.gone; i++ {
			tomb(w.code, skus.next(), recent(), "withdrawn")
		}
	}
	// Dublin's own lines under W11.
	for i := 0; i < 700; i++ {
		level("W11", skus.next(), recent(), "live")
	}
	// Dublin's levels from before the move, under W03, never withdrawn there; every one of those
	// SKUs was reissued under W11, and 61 were later withdrawn at Dublin. The 61 are SKUs whose
	// W03 key sits on a later partition than their W11 key.
	var high, low []string
	for len(high) < 61 || len(high)+len(low) < 277 {
		sku := skus.next()
		if partitionOf("W03:"+sku, 12) > partitionOf("W11:"+sku, 12) && len(high) < 61 {
			high = append(high, sku)
		} else if len(low) < 277-61 {
			low = append(low, sku)
		}
	}
	for _, sku := range high {
		level("W03", sku, old(), "stale-dublin")
		tomb("W11", sku, recent(), "withdrawn-dublin")
	}
	for _, sku := range low {
		level("W03", sku, old(), "stale-dublin")
		level("W11", sku, recent(), "reissued")
	}
	return out
}

func inventoryStream(keys []*StockKey, schemas map[int]avro.Schema) (*stream, error) {
	st := newStream("inventory.state", 12, true)
	var items []timed
	for _, k := range keys {
		key := k.Code + ":" + k.SKU
		rec := bundle.Rec{Key: []byte(key), TS: k.Broker.UnixMilli()}
		if k.Level != nil {
			writer := idInventoryV1
			if !k.Level.AsOf.Before(inventoryV2From) {
				writer = idInventoryV2
			}
			body, err := avro.Marshal(schemas[writer], *k.Level)
			if err != nil {
				return nil, err
			}
			rec.Value = wire(writer, body)
		}
		items = append(items, timed{part: partitionOf(key, 12), broker: k.Broker, tie: key, rec: rec})
	}
	st.fill(items)
	return st, nil
}

// stockTruth is what the warehouses hold: every live key by its current owner, except Dublin's
// levels left under W03 from before the move.
func stockTruth(keys []*StockKey) []map[string]any {
	byCode := map[string]string{}
	for _, w := range warehouses {
		byCode[w.Code] = w.ID
	}
	var out []map[string]any
	for _, k := range keys {
		if k.Level == nil || k.Kind == "stale-dublin" {
			continue
		}
		out = append(out, map[string]any{"warehouse_id": byCode[k.Code], "sku": k.SKU, "on_hand": k.Level.OnHand,
			"reserved": k.Level.Reserved, "as_of": k.Level.AsOf.UTC().Format(time.RFC3339Nano), "kind": k.Kind})
	}
	sort.Slice(out, func(i, j int) bool {
		a, b := out[i]["warehouse_id"].(string)+out[i]["sku"].(string), out[j]["warehouse_id"].(string)+out[j]["sku"].(string)
		return strings.Compare(a, b) < 0
	})
	return out
}
