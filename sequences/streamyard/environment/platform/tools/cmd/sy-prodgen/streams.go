package main

import (
	"encoding/binary"
	"encoding/json"
	"fmt"
	"sort"
	"strconv"
	"time"

	"github.com/hamba/avro/v2"

	"sytools/bundle"
)

// Avro types the generator writes with (each writer schema reads the fields it has).
type avroLine struct {
	SKU            string `avro:"sku"`
	Qty            int32  `avro:"qty"`
	UnitPriceMinor int64  `avro:"unit_price_minor"`
	LineTotalMinor int64  `avro:"line_total_minor"`
}

type avroSource struct {
	DeviceType string  `avro:"device_type"`
	DeviceID   string  `avro:"device_id"`
	Firmware   *string `avro:"firmware"`
}

type avroOrder struct {
	OrderID       string      `avro:"order_id"`
	StoreID       string      `avro:"store_id"`
	OccurredAt    time.Time   `avro:"occurred_at"`
	Currency      string      `avro:"currency"`
	TotalMinor    int64       `avro:"total_minor"`
	Lines         []avroLine  `avro:"lines"`
	Fulfilment    string      `avro:"fulfilment"`
	CouponCode    *string     `avro:"coupon_code"`
	CustomerID    *string     `avro:"customer_id"`
	DeliverySpeed string      `avro:"delivery_speed"`
	Source        *avroSource `avro:"source"`
}

func wire(id int, body []byte) []byte {
	out := make([]byte, 5, 5+len(body))
	binary.BigEndian.PutUint32(out[1:], uint32(id))
	return append(out, body...)
}

// encodeSale sets a sale's value.
func encodeSale(s *Sale, schemas map[int]avro.Schema) error {
	if s.JSON {
		s.Value = kioskJSON(s)
		return nil
	}
	o := avroOrder{OrderID: s.ID, StoreID: s.Store.ID, OccurredAt: s.Occurred.Truncate(time.Millisecond), Currency: s.Store.Currency,
		TotalMinor: s.Total, Fulfilment: s.Fulfil, CouponCode: s.Coupon, CustomerID: s.Customer, DeliverySpeed: s.Speed}
	for _, l := range s.Lines {
		o.Lines = append(o.Lines, avroLine{l.SKU, l.Qty, l.Unit, l.Total})
	}
	if s.Writer == idOrdersV4 || s.Writer == idPilot {
		src := &avroSource{DeviceType: s.Channel, DeviceID: s.Device}
		if s.Firmware != "" {
			src.Firmware = ptr(s.Firmware)
		}
		o.Source = src
	}
	body, err := avro.Marshal(schemas[s.Writer], o)
	if err != nil {
		return fmt.Errorf("order %s (writer %d): %w", s.ID, s.Writer, err)
	}
	if s.Truncated {
		// Cut short in transmission: inside the bytes of the order id, the first field.
		body = body[:1+len(s.ID)/2]
	}
	s.Value = wire(s.Writer, body)
	return nil
}

type jsonItem struct {
	SKU   string `json:"sku"`
	Qty   int32  `json:"qty"`
	Price string `json:"price"`
}

type jsonMsg struct {
	Type     string     `json:"type"`
	OrderID  string     `json:"order_id"`
	Store    string     `json:"store"`
	Kiosk    string     `json:"kiosk"`
	At       string     `json:"at"`
	Currency string     `json:"currency"`
	Items    []jsonItem `json:"items,omitempty"`
	Total    string     `json:"total"`
}

func decimal(minor int64) string {
	sign := ""
	if minor < 0 {
		sign, minor = "-", -minor
	}
	return fmt.Sprintf("%s%d.%02d", sign, minor/100, minor%100)
}

func kioskJSON(s *Sale) []byte {
	m := jsonMsg{Type: "placed", OrderID: s.ID, Store: s.Store.ID, Kiosk: s.Device,
		At: s.True.In(s.Store.Zone).Format("2006-01-02 15:04:05"), Currency: s.Store.Currency, Total: decimal(s.Total)}
	if s.CancelOf != nil {
		m.Type = "cancelled"
	} else {
		for _, l := range s.Lines {
			p := decimal(l.Unit)
			if s.Malformed {
				p = fmt.Sprintf("%d,%02d", l.Unit/100, l.Unit%100)
			}
			m.Items = append(m.Items, jsonItem{l.SKU, l.Qty, p})
		}
	}
	out, _ := json.Marshal(m)
	return out
}

// stream is one topic's records, by partition, in offset order.
type stream struct {
	name    string
	parts   int32
	configs map[string]string
	recs    [][]bundle.Rec
}

func newStream(name string, parts int32, compact bool) *stream {
	cfg := map[string]string{"retention.ms": "-1", "retention.bytes": "-1", "segment.bytes": "1073741824", "segment.ms": "2592000000"}
	if compact {
		cfg["cleanup.policy"] = "compact"
	}
	return &stream{name: name, parts: parts, configs: cfg, recs: make([][]bundle.Rec, parts)}
}

// timed is a record waiting to be placed on its partition in broker-time order.
type timed struct {
	part   int32
	broker time.Time
	tie    string
	rec    bundle.Rec
	place  func(p int32, off int64)
}

// fill sorts records per partition by broker time and assigns offsets.
func (st *stream) fill(items []timed) {
	sort.SliceStable(items, func(i, j int) bool {
		if items[i].part != items[j].part {
			return items[i].part < items[j].part
		}
		if !items[i].broker.Equal(items[j].broker) {
			return items[i].broker.Before(items[j].broker)
		}
		return items[i].tie < items[j].tie
	})
	for _, it := range items {
		off := int64(len(st.recs[it.part]))
		st.recs[it.part] = append(st.recs[it.part], it.rec)
		if it.place != nil {
			it.place(it.part, off)
		}
	}
}

func (st *stream) write(b *bundle.Writer, m *bundle.Manifest) {
	hwm := make([]int64, st.parts)
	for p := int32(0); p < st.parts; p++ {
		hwm[p] = int64(len(st.recs[p]))
		for _, r := range st.recs[p] {
			m.Records++
			m.Bytes += int64(len(r.Key) + len(r.Value))
		}
		b.Frame('P', bundle.EncodeRecords(bundle.PartHeader{Topic: st.name, Part: p, Count: hwm[p]}, st.recs[p]))
	}
	m.Topics[st.name] = hwm
}

func (st *stream) spec() bundle.TopicSpec {
	return bundle.TopicSpec{Name: st.name, Partitions: st.parts, Configs: st.configs}
}

// offsetAt is the first offset of a partition with a broker time at or after t.
func (st *stream) offsetAt(p int32, t time.Time) int64 {
	recs := st.recs[p]
	return int64(sort.Search(len(recs), func(i int) bool { return recs[i].TS >= t.UnixMilli() }))
}

// ordersStreams builds orders.v2 and orders.json from the sales.
func ordersStreams(sales []*Sale, schemas map[int]avro.Schema) (*stream, *stream, error) {
	v2 := newStream("orders.v2", 6, false)
	js := newStream("orders.json", 3, false)
	var a, b []timed
	for _, s := range sales {
		if err := encodeSale(s, schemas); err != nil {
			return nil, nil, err
		}
		s := s
		rec := bundle.Rec{Key: []byte(s.Store.ID), Value: s.Value, TS: s.Broker.UnixMilli()}
		if len(s.ID)%5 == 0 {
			rec.Headers = []bundle.Header{{K: "traceparent", V: fmt.Sprintf("00-%032x-%016x-01", hash64(s.ID), hash64(s.ID+"/span"))}}
		}
		it := timed{broker: s.Broker, tie: s.ID + strconv.FormatBool(s.CancelOf != nil), rec: rec,
			place: func(p int32, off int64) { s.Partition, s.Offset = p, off }}
		if s.JSON {
			it.part = partitionOf(s.Store.ID, js.parts)
			b = append(b, it)
		} else {
			it.part = partitionOf(s.Store.ID, v2.parts)
			a = append(a, it)
		}
	}
	v2.fill(a)
	js.fill(b)
	return v2, js, nil
}

func hash64(s string) uint64 {
	var h uint64 = 1469598103934665603
	for i := 0; i < len(s); i++ {
		h ^= uint64(s[i])
		h *= 1099511628211
	}
	return h
}
