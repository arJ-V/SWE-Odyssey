package main

import (
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"math/rand/v2"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
	_ "time/tzdata"

	"sytools/bundle"
)

func main() {
	schemas := flag.String("schemas", "", "the repository's schemas/ directory")
	out := flag.String("out", "", "output directory")
	flag.Parse()
	if *schemas == "" || *out == "" {
		fmt.Fprintln(os.Stderr, "usage: sy-prodgen --schemas <repo>/schemas --out <dir>")
		os.Exit(2)
	}
	if err := run(*schemas, *out); err != nil {
		fmt.Fprintln(os.Stderr, "sy-prodgen:", err)
		os.Exit(1)
	}
}

func run(schemasDir, out string) error {
	t0 := time.Now()
	rng := rand.New(rand.NewPCG(20261130, 1))
	w := &World{byID: map[string]*Store{}}
	w.stores = initStores(rng)
	for _, s := range w.stores {
		w.byID[s.ID] = s
	}
	regs, schemas, err := buildRegistry(schemasDir)
	if err != nil {
		return err
	}
	w.regs = regs

	og := newOrderGen(rng, w.stores)
	og.generate()
	og.plant()
	w.sales = og.sales
	if w.v2, w.js, err = ordersStreams(w.sales, schemas); err != nil {
		return err
	}
	for _, s := range w.sales {
		if s.Writer == idPilot && (w.pilotFirst == 0 || s.Offset < w.pilotFirst) {
			w.pilotPartition, w.pilotFirst = s.Partition, s.Offset
		}
	}
	w.refunds = makeRefunds(rng, w.sales)
	if w.refundsSt, err = refundsStream(w.refunds, schemas); err != nil {
		return err
	}
	w.dups = refundDuplicates(w.refunds)
	w.payments = makePayments(rng, w.sales, w.stores, og.orderIDs)
	if w.paymentsSt, err = paymentsStream(w.payments, schemas); err != nil {
		return err
	}
	w.ships = makeShipments(rng, w.sales)
	w.resent = resend(rng, w.ships)
	if w.shipSt, err = shipmentsStream(w.ships, w.resent, schemas); err != nil {
		return err
	}
	w.stock = makeInventory(rng)
	if w.invSt, err = inventoryStream(w.stock, schemas); err != nil {
		return err
	}
	// Group offsets first need the order streams; dead letters need the stop points.
	w.stopJSON = make([]int64, w.js.parts)
	for p := range w.stopJSON {
		w.stopJSON[p] = w.js.offsetAt(int32(p), jsonStopped)
	}
	w.deadLetters()
	w.groupOffsets()

	// The Redpanda side.
	rpDir := filepath.Join(out, "redpanda")
	if err := os.MkdirAll(rpDir, 0o755); err != nil {
		return err
	}
	b, err := bundle.NewWriter(filepath.Join(rpDir, "production.bundle"))
	if err != nil {
		return err
	}
	m := bundle.Manifest{Topics: map[string][]int64{}, Groups: map[string]map[string][]int64{}, Subjects: map[string][]int{}}
	streams := []*stream{w.v2, w.js, w.refundsSt, w.paymentsSt, w.shipSt, w.invSt, w.dlqOrders, w.dlqPayments, w.dlqJSON}
	for _, st := range streams {
		b.JSON('T', st.spec())
	}
	writeRegistry(b, regs, &m)
	for _, st := range streams {
		st.write(b, &m)
	}
	w.writeGroups(b, &m)
	if err := b.Close(); err != nil {
		return err
	}
	mf, _ := json.MarshalIndent(m, "", " ")
	if err := os.WriteFile(filepath.Join(rpDir, "manifest.json"), mf, 0o644); err != nil {
		return err
	}

	// The Postgres side.
	if err := writePG(w, filepath.Join(out, "pg"), rand.New(rand.NewPCG(20261130, 2))); err != nil {
		return err
	}

	// What graders expect.
	if err := writeFacts(w, filepath.Join(out, "facts")); err != nil {
		return err
	}
	fmt.Fprintf(os.Stderr, "sy-prodgen: %d records, %d MB, %d schema ids, %d groups in %.1fs\n", m.Records, m.Bytes>>20, m.Schemas,
		len(m.Groups), time.Since(t0).Seconds())
	return nil
}

// ---- facts ---------------------------------------------------------------------------------------

type gzCSV struct {
	f *os.File
	z *gzip.Writer
	h []byte
}

func newGzCSV(path string, header ...string) (*gzCSV, error) {
	f, err := os.Create(path)
	if err != nil {
		return nil, err
	}
	z, _ := gzip.NewWriterLevel(f, gzip.BestCompression)
	z.ModTime = time.Time{}
	g := &gzCSV{f: f, z: z}
	g.row(toAny(header)...)
	return g, nil
}

func toAny(ss []string) []any {
	out := make([]any, len(ss))
	for i, s := range ss {
		out[i] = s
	}
	return out
}

func (g *gzCSV) row(vals ...any) {
	parts := make([]string, len(vals))
	for i, v := range vals {
		switch x := v.(type) {
		case time.Time:
			parts[i] = x.UTC().Format("2006-01-02T15:04:05.000Z")
		case *time.Time:
			if x != nil {
				parts[i] = x.UTC().Format("2006-01-02T15:04:05.000Z")
			}
		case *string:
			if x != nil {
				parts[i] = *x
			}
		default:
			parts[i] = fmt.Sprint(x)
		}
	}
	line := strings.Join(parts, ",") + "\n"
	g.z.Write([]byte(line))
	sum := sha256.Sum256(append(g.h, line...))
	g.h = sum[:]
}

func (g *gzCSV) close() (string, error) {
	if err := g.z.Close(); err != nil {
		return "", err
	}
	return hex.EncodeToString(g.h), g.f.Close()
}

func linesText(ls []Line) string {
	var parts []string
	for _, l := range ls {
		parts = append(parts, fmt.Sprintf("%s:%d:%d:%d", l.SKU, l.Qty, l.Unit, l.Total))
	}
	return strings.Join(parts, ";")
}

func writeFacts(w *World, dir string) error {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	facts := map[string]any{"snapshot": snapshot.Format(time.RFC3339)}
	partOf := map[string]int32{}
	for _, s := range w.stores {
		partOf[s.ID] = partitionOf(s.ID, 6)
	}
	hwm := func(st *stream) []int64 {
		out := []int64{}
		for _, r := range st.recs {
			out = append(out, int64(len(r)))
		}
		return out
	}
	facts["orders_v2"] = map[string]any{"partition_of_store": partOf, "hwm": hwm(w.v2)}
	facts["groups"] = w.groups

	// SX-02.
	dupIDs := map[string]int{}
	for _, r := range w.dups {
		dupIDs[r.ID]++
	}
	var legit [][]string
	byOrder := map[string][]*Refund{}
	for _, r := range w.refunds {
		if r.Legit {
			byOrder[r.OrderID] = append(byOrder[r.OrderID], r)
		}
	}
	for _, o := range sortedKeys(byOrder) {
		legit = append(legit, []string{byOrder[o][0].ID, byOrder[o][1].ID})
	}
	facts["sx02"] = map[string]any{"distinct_refunds": len(w.refunds), "duplicate_rows": len(w.dups), "duplicated": dupIDs,
		"legit_pairs": legit, "rows": len(w.refunds) + len(w.dups)}

	// SX-03: every shipment's truth.
	g, err := newGzCSV(filepath.Join(dir, "shipments.csv.gz"), "shipment_id", "order_id", "warehouse_id", "status", "carrier",
		"weight_g", "dispatched_at", "delivered_at", "last_seq")
	if err != nil {
		return err
	}
	shipCount := 0
	for _, sh := range w.ships {
		last := sh.Events[len(sh.Events)-1]
		var disp, deliv *time.Time
		for _, ev := range sh.Events {
			t := ev.Occurred
			if ev.Status == "DISPATCHED" {
				disp = &t
			}
			if ev.Status == "DELIVERED" {
				deliv = &t
			}
		}
		g.row(sh.ID, sh.OrderID, sh.Warehouse, last.Status, sh.Carrier, sh.Grams, disp, deliv, last.Seq)
		shipCount++
	}
	shipDigest, err := g.close()
	if err != nil {
		return err
	}
	regress := 0
	for _, ev := range w.resent {
		if ev.Status == "DISPATCHED" && ev.Ship.Events[len(ev.Ship.Events)-1].Status == "DELIVERED" && ev.Ship.Events[len(ev.Ship.Events)-1].Broker.Before(resendAt) {
			regress++
		}
	}
	facts["sx03"] = map[string]any{"shipments": shipCount, "resent": len(w.resent),
		"regressions": regress, "digest": shipDigest, "hwm": hwm(w.shipSt)}

	// SX-04: the backlog of orders-json-sink.
	var placed []map[string]any
	var cancelled []map[string]any
	for _, s := range w.sales {
		if !s.JSON || s.Offset < w.stopJSON[s.Partition] {
			continue
		}
		if s.CancelOf != nil {
			cancelled = append(cancelled, map[string]any{"order_id": s.ID, "cancelled_at": s.True.Truncate(time.Second).Format(time.RFC3339),
				"store_id": s.Store.ID, "partition": s.Partition, "offset": s.Offset})
			continue
		}
		placed = append(placed, map[string]any{"order_id": s.ID, "store_id": s.Store.ID, "placed_at": s.True.Truncate(time.Second).Format(time.RFC3339),
			"currency": s.Store.Currency, "gross_minor": s.Total, "device_id": s.Device, "lines": linesText(s.Lines),
			"partition": s.Partition, "offset": s.Offset})
	}
	facts["sx04"] = map[string]any{"backlog": len(placed) + len(cancelled), "placed": placed, "cancelled": cancelled,
		"json_letters": countLetters(w.letters, "dlq.orders-json-sink"), "orders_json_hwm": hwm(w.js), "stopped_at": w.stopJSON}

	// SX-05: the stalled partition.
	var behind []map[string]any
	var truncated []int64
	var courier []string
	valid := 0
	for _, s := range w.sales {
		if s.JSON || s.Partition != w.pilotPartition || s.Offset < w.pilotFirst {
			continue
		}
		if s.Truncated {
			truncated = append(truncated, s.Offset)
			continue
		}
		if s.Writer == idPilot {
			valid++
			if s.Fulfil == "PARTNER_COURIER" {
				courier = append(courier, s.ID)
			}
		}
		behind = append(behind, map[string]any{"order_id": s.ID, "store_id": s.Store.ID, "offset": s.Offset, "writer": s.Writer,
			"gross_minor": s.Total, "fulfilment": s.Fulfil, "lines": linesText(s.Lines), "invalid": s.Invalid})
	}
	sort.Slice(truncated, func(i, j int) bool { return truncated[i] < truncated[j] })
	sort.Strings(courier)
	facts["sx05"] = map[string]any{"partition": w.pilotPartition, "first_offset": w.pilotFirst, "hwm": len(w.v2.recs[w.pilotPartition]),
		"truncated_offsets": truncated, "valid_pilot": valid, "partner_courier": courier, "behind": behind,
		"old_letters": countLetters(w.letters, "dlq.orders-sink")}

	// SX-06: stock truth.
	sg, err := newGzCSV(filepath.Join(dir, "stock.csv.gz"), "warehouse_id", "sku", "on_hand", "reserved", "as_of", "kind")
	if err != nil {
		return err
	}
	counts := map[string]int{}
	kinds := map[string]int{}
	for _, r := range stockTruth(w.stock) {
		sg.row(r["warehouse_id"], r["sku"], r["on_hand"], r["reserved"], r["as_of"], r["kind"])
		counts[r["warehouse_id"].(string)]++
	}
	for _, k := range w.stock {
		kinds[k.Kind]++
	}
	stockDigest, err := sg.close()
	if err != nil {
		return err
	}
	var withdrawn []string
	for _, k := range w.stock {
		if k.Kind == "withdrawn-dublin" {
			withdrawn = append(withdrawn, k.SKU)
		}
	}
	sort.Strings(withdrawn)
	facts["sx06"] = map[string]any{"lines_by_warehouse": counts, "keys_by_kind": kinds, "digest": stockDigest,
		"withdrawn_dublin": withdrawn, "hwm": hwm(w.invSt)}

	// SX-07: minute totals.
	mt := w.minuteTruth(true)
	naive := w.minuteTruth(false)
	mg, err := newGzCSV(filepath.Join(dir, "minutes.csv.gz"), "store_id", "minute", "orders", "gross_minor", "currency")
	if err != nil {
		return err
	}
	keys := make([]minuteKey, 0, len(mt.totals))
	for k := range mt.totals {
		keys = append(keys, k)
	}
	sort.Slice(keys, func(i, j int) bool {
		if keys[i].store != keys[j].store {
			return keys[i].store < keys[j].store
		}
		return keys[i].minute < keys[j].minute
	})
	for _, k := range keys {
		v := mt.totals[k]
		mg.row(k.store, time.UnixMilli(k.minute).UTC(), v.orders, v.gross, w.storeOf(k.store).Currency)
	}
	minuteDigest, err := mg.close()
	if err != nil {
		return err
	}
	lateStores := map[string]int{}
	var lateOffsets [][2]int64
	for _, s := range mt.late {
		lateStores[s.Store.ID]++
		lateOffsets = append(lateOffsets, [2]int64{int64(s.Partition), s.Offset})
	}
	var undecodable [][2]int64
	for _, s := range mt.undecodable {
		undecodable = append(undecodable, [2]int64{int64(s.Partition), s.Offset})
	}
	anchor := mt.totals[minuteKey{"303", anchorMinute.UnixMilli()}]
	naiveAnchor := naive.totals[minuteKey{"303", anchorMinute.UnixMilli()}]
	seek := []int64{}
	for p := int32(0); p < w.v2.parts; p++ {
		seek = append(seek, w.v2.offsetAt(p, seekPoint))
	}
	facts["sx07"] = map[string]any{"minutes": len(keys), "digest": minuteDigest, "late": len(mt.late), "late_by_store": lateStores,
		"late_offsets": lateOffsets, "undecodable": undecodable, "naive_late": len(naive.late),
		"anchor_303": map[string]any{"minute": anchorMinute.Format(time.RFC3339), "gross_minor": anchor.gross, "orders": anchor.orders,
			"as_given_gross_minor": naiveAnchor.gross}, "seek_offsets": seek, "prototype_offsets": w.groups["order-minutes"]["orders.v2"]}

	// SX-08: daily totals.
	prod := w.dailyProduction()
	truth := w.dailyTruth()
	dg, err := newGzCSV(filepath.Join(dir, "daily.csv.gz"), "store_id", "day", "currency", "prod_orders", "prod_gross", "truth_orders", "truth_gross")
	if err != nil {
		return err
	}
	all := map[dayKey]*dayTotal{}
	for k := range prod {
		all[k] = nil
	}
	for k := range truth {
		all[k] = nil
	}
	for _, k := range sortedDayKeys(all) {
		p, t := prod[k], truth[k]
		if p == nil {
			p = &dayTotal{}
		}
		if t == nil {
			t = &dayTotal{}
		}
		dg.row(k.store, k.day, w.storeOf(k.store).Currency, p.orders, p.gross, t.orders, t.gross)
	}
	dailyDigest, err := dg.close()
	if err != nil {
		return err
	}
	s214 := dayKey{"214", "2026-11-22"}
	facts["sx08"] = map[string]any{"digest": dailyDigest, "store_214_2026_11_22": map[string]any{"prod": prod[s214].gross, "truth": truth[s214].gross},
		"replay_start": w.replayStart, "replay_end": w.replayEnd, "daily_stop": w.dailyStop}

	data, _ := json.MarshalIndent(facts, "", " ")
	return os.WriteFile(filepath.Join(dir, "production.json"), data, 0o644)
}

func countLetters(ls []letter, topic string) int {
	n := 0
	for _, l := range ls {
		if l.topic == topic {
			n++
		}
	}
	return n
}
