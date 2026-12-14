package main

import (
	"fmt"
	"sort"
	"strconv"
	"time"

	"sytools/bundle"
)

var (
	replayAt    = time.Date(2026, 11, 27, 8, 55, 0, 0, time.UTC)
	replayFrom  = time.Date(2026, 11, 20, 0, 0, 0, 0, time.UTC)
	dailyPaused = time.Date(2026, 11, 27, 9, 40, 0, 0, time.UTC)
	prototypeAt = time.Date(2026, 10, 15, 0, 0, 0, 0, time.UTC)
	envelopeV2  = time.Date(2026, 9, 22, 0, 0, 0, 0, time.UTC)
)

// World is production.
type World struct {
	stores   []*Store
	byID     map[string]*Store
	sales    []*Sale
	refunds  []*Refund
	dups     []*Refund
	payments []*Payment
	ships    []*Shipment
	resent   []*ShipEvent
	stock    []*StockKey
	regs     []registration

	v2, js, refundsSt, paymentsSt, shipSt, invSt *stream
	dlqOrders, dlqPayments, dlqJSON              *stream

	groups map[string]map[string][]int64 // group -> topic -> offsets

	// derived
	pilotPartition int32
	pilotFirst     int64
	stopJSON       []int64
	replayStart    []int64
	replayEnd      []int64
	dailyStop      []int64
	letters        []letter
}

type letter struct {
	topic           string
	offset          int64
	originTopic     string
	originPartition int32
	originOffset    int64
	reason, err     string
	consumer        string
	deadAt          time.Time
	envelope        int
}

func (w *World) storeOf(id string) *Store { return w.byID[id] }

// groupOffsets sets every production group's committed offsets.
func (w *World) groupOffsets() {
	hwm := func(st *stream) []int64 {
		out := make([]int64, st.parts)
		for p := range out {
			out[p] = int64(len(st.recs[p]))
		}
		return out
	}
	at := func(st *stream, t time.Time) []int64 {
		out := make([]int64, st.parts)
		for p := range out {
			out[p] = st.offsetAt(int32(p), t)
		}
		return out
	}
	w.groups = map[string]map[string][]int64{}
	set := func(g, topic string, offs []int64) {
		if w.groups[g] == nil {
			w.groups[g] = map[string][]int64{}
		}
		w.groups[g][topic] = offs
	}
	ordersSink := hwm(w.v2)
	ordersSink[w.pilotPartition] = w.pilotFirst
	set("orders-sink", "orders.v2", ordersSink)
	w.stopJSON = at(w.js, jsonStopped)
	set("orders-json-sink", "orders.json", w.stopJSON)
	w.dailyStop = at(w.v2, dailyPaused)
	w.replayStart = at(w.v2, replayFrom)
	w.replayEnd = at(w.v2, replayAt)
	set("store-daily", "orders.v2", w.dailyStop)
	set("store-daily", "orders.json", hwm(w.js))
	set("refunds-sink", "refunds.v1", hwm(w.refundsSt))
	set("payments-sink", "payments.v1", hwm(w.paymentsSt))
	set("audit-indexer", "dlq.orders-sink", hwm(w.dlqOrders))
	set("audit-indexer", "dlq.payments-sink", hwm(w.dlqPayments))
	set("audit-indexer", "dlq.orders-json-sink", hwm(w.dlqJSON))
	set("order-minutes", "orders.v2", at(w.v2, prototypeAt))
	search := hwm(w.v2)
	for p := range search {
		if search[p] > 7 {
			search[p] -= 7
		}
	}
	set("search-indexer", "orders.v2", search)
	set("marketing-attrib", "orders.v2", at(w.v2, snapshot.Add(-150*time.Minute)))
	set("loyalty-accrual", "orders.v2", hwm(w.v2))
	set("finance-recon", "payments.v1", hwm(w.paymentsSt))
	set("wms-internal", "shipments.v1", hwm(w.shipSt))
	set("stock-mirror", "inventory.state", hwm(w.invSt))
}

func (w *World) writeGroups(b *bundle.Writer, m *bundle.Manifest) {
	for _, g := range sortedKeys(w.groups) {
		m.Groups[g] = map[string][]int64{}
		for _, topic := range sortedKeys(w.groups[g]) {
			offs := w.groups[g][topic]
			for p, o := range offs {
				meta := ""
				if g == "order-minutes" {
					meta = "0029_order_minutes_prototype"
				}
				b.JSON('G', bundle.GroupCommit{Group: g, Topic: topic, Part: int32(p), Offset: o, Metadata: meta})
			}
			m.Groups[g][topic] = offs
		}
	}
}

// deadLetters builds the three dead-letter topics as their consumers wrote them.
func (w *World) deadLetters() {
	w.dlqOrders = newStream("dlq.orders-sink", 1, false)
	w.dlqPayments = newStream("dlq.payments-sink", 1, false)
	w.dlqJSON = newStream("dlq.orders-json-sink", 1, false)
	type pending struct {
		st *stream
		l  letter
		k  []byte
		v  []byte
	}
	var all []pending
	for _, s := range w.sales {
		if s.Invalid && !s.JSON {
			all = append(all, pending{w.dlqOrders, letter{originTopic: "orders.v2", originPartition: s.Partition, originOffset: s.Offset,
				reason: "invalid", err: fmt.Sprintf("invalid order: negative total %d", s.Total), consumer: "sy-orders",
				deadAt: s.Broker.Add(1200 * time.Millisecond), envelope: 2}, []byte(s.Store.ID), s.Value})
		}
		if s.Malformed && s.Offset < w.stopJSON[s.Partition] {
			l := s.Lines[0]
			raw := fmt.Sprintf("%d,%02d", l.Unit/100, l.Unit%100)
			all = append(all, pending{w.dlqJSON, letter{originTopic: "orders.json", originPartition: s.Partition, originOffset: s.Offset,
				reason: "invalid", err: fmt.Sprintf("invalid kiosk message: item 1: money: %q: strconv.ParseInt: parsing %q: invalid syntax", raw, raw),
				consumer: "sy-kiosk-json", deadAt: s.Broker.Add(900 * time.Millisecond), envelope: 2}, []byte(s.Store.ID), s.Value})
		}
	}
	for _, p := range w.payments {
		if !p.Bad {
			continue
		}
		msg := fmt.Sprintf("payment %s: amount %d", p.PaymentID, p.AmountMinor)
		if p.Currency == "SEK" {
			msg = fmt.Sprintf("payment %s: unknown currency %q", p.PaymentID, p.Currency)
		}
		env := 2
		if p.Broker.Before(envelopeV2) {
			env = 1
		}
		val := w.paymentsSt.recs[p.Partition][p.Offset].Value
		all = append(all, pending{w.dlqPayments, letter{originTopic: "payments.v1", originPartition: p.Partition, originOffset: p.Offset,
			reason: "invalid", err: msg, consumer: "sy-payments", deadAt: p.Broker.Add(800 * time.Millisecond), envelope: env},
			[]byte(p.OrderID), val})
	}
	sort.SliceStable(all, func(i, j int) bool { return all[i].l.deadAt.Before(all[j].l.deadAt) })
	for _, x := range all {
		l := x.l
		l.topic = x.st.name
		l.offset = int64(len(x.st.recs[0]))
		var hs []bundle.Header
		if l.envelope == 2 {
			hs = []bundle.Header{{K: "sy-origin-topic", V: l.originTopic}, {K: "sy-origin-partition", V: strconv.Itoa(int(l.originPartition))},
				{K: "sy-origin-offset", V: strconv.FormatInt(l.originOffset, 10)}, {K: "sy-reason", V: l.reason}, {K: "sy-error", V: l.err},
				{K: "sy-consumer", V: l.consumer}, {K: "sy-dead-at", V: l.deadAt.UTC().Format(time.RFC3339Nano)}}
		} else {
			hs = []bundle.Header{{K: "x-origin-topic", V: l.originTopic}, {K: "x-origin-partition", V: strconv.Itoa(int(l.originPartition))},
				{K: "x-origin-offset", V: strconv.FormatInt(l.originOffset, 10)}, {K: "x-error", V: l.err}, {K: "x-consumer", V: l.consumer}}
		}
		x.st.recs[0] = append(x.st.recs[0], bundle.Rec{Key: x.k, Value: x.v, TS: l.deadAt.UnixMilli(), Headers: hs})
		w.letters = append(w.letters, l)
	}
}

// landedOrders is what orders-sink and orders-json-sink landed: the orders table.
func (w *World) landedOrders() []*Sale {
	var out []*Sale
	for _, s := range w.sales {
		switch {
		case s.CancelOf != nil:
		case s.JSON:
			if !s.Malformed && s.Offset < w.stopJSON[s.Partition] {
				out = append(out, s)
			}
		default:
			if !s.Invalid && s.Offset < w.groups["orders-sink"]["orders.v2"][s.Partition] {
				out = append(out, s)
			}
		}
	}
	return out
}

// cancelledLanded reports whether orders-json-sink applied a sale's cancellation.
func (w *World) cancelledLanded(s *Sale) bool {
	c := s.Cancelled
	return c != nil && c.Offset < w.stopJSON[c.Partition]
}

type dayKey struct {
	store string
	day   string
}

type dayTotal struct {
	orders int
	gross  int64
}

// localDay is the store-local date of what a record says.
func localDay(s *Store, t time.Time) string { return t.In(s.Zone).Format(time.DateOnly) }

// dailyContribution is what a record adds to store_daily_totals, as sy-daily reads it.
func dailyContribution(s *Sale) (dayKey, int, int64, bool) {
	switch {
	case s.Truncated, s.Invalid, s.Malformed:
		return dayKey{}, 0, 0, false
	case s.CancelOf != nil:
		return dayKey{s.Store.ID, localDay(s.Store, s.True)}, -1, -s.Total, true
	case s.JSON:
		return dayKey{s.Store.ID, localDay(s.Store, s.True)}, 1, s.Total, true
	}
	return dayKey{s.Store.ID, localDay(s.Store, s.Occurred)}, 1, s.Total, true
}

// dailyProduction is store_daily_totals as production holds it: everything single, except the
// orders.v2 records between the replay's start offsets and the end of the log at 08:55, counted
// twice; nothing after 09:40 on the 27th.
func (w *World) dailyProduction() map[dayKey]*dayTotal {
	out := map[dayKey]*dayTotal{}
	for _, s := range w.sales {
		k, n, g, ok := dailyContribution(s)
		if !ok {
			continue
		}
		times := 1
		if !s.JSON {
			switch {
			case s.Offset >= w.dailyStop[s.Partition]:
				times = 0
			case s.Offset >= w.replayStart[s.Partition] && s.Offset < w.replayEnd[s.Partition]:
				times = 2
			}
		}
		if times == 0 {
			continue
		}
		t := out[k]
		if t == nil {
			t = &dayTotal{}
			out[k] = t
		}
		t.orders += n * times
		t.gross += g * int64(times)
	}
	return out
}

// dailyTruth is what store_daily_totals should hold once every record up to the snapshot is
// counted once (the pilot's orders included, the three truncated records not).
func (w *World) dailyTruth() map[dayKey]*dayTotal {
	out := map[dayKey]*dayTotal{}
	for _, s := range w.sales {
		k, n, g, ok := dailyContribution(s)
		if !ok {
			continue
		}
		t := out[k]
		if t == nil {
			t = &dayTotal{}
			out[k] = t
		}
		t.orders += n
		t.gross += g
	}
	return out
}
