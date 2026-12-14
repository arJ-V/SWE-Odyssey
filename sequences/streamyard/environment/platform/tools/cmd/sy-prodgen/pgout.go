package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"math/rand/v2"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

// tsv writes one table in COPY text format.
type tsv struct {
	f    *os.File
	w    *bufio.Writer
	name string
	cols []string
}

func newTSV(dir, table string, cols ...string) (*tsv, error) {
	f, err := os.Create(filepath.Join(dir, table+".tsv"))
	if err != nil {
		return nil, err
	}
	return &tsv{f: f, w: bufio.NewWriterSize(f, 1<<20), name: table, cols: cols}, nil
}

var copyEscaper = strings.NewReplacer(`\`, `\\`, "\t", `\t`, "\n", `\n`, "\r", `\r`)

func cell(v any) string {
	switch x := v.(type) {
	case nil:
		return `\N`
	case *string:
		if x == nil {
			return `\N`
		}
		return copyEscaper.Replace(*x)
	case string:
		return copyEscaper.Replace(x)
	case time.Time:
		return x.UTC().Format("2006-01-02 15:04:05.000000+00")
	case *time.Time:
		if x == nil {
			return `\N`
		}
		return x.UTC().Format("2006-01-02 15:04:05.000000+00")
	case bool:
		if x {
			return "t"
		}
		return "f"
	case map[string]int64:
		b, _ := json.Marshal(x)
		return string(b)
	case map[string]string:
		b, _ := json.Marshal(x)
		return string(b)
	default:
		return fmt.Sprint(x)
	}
}

func (t *tsv) row(vals ...any) {
	for i, v := range vals {
		if i > 0 {
			t.w.WriteByte('\t')
		}
		t.w.WriteString(cell(v))
	}
	t.w.WriteByte('\n')
}

func (t *tsv) close() error {
	if err := t.w.Flush(); err != nil {
		return err
	}
	return t.f.Close()
}

// ledger is production's ops_applied (steps pruned from the tree long ago).
var ledgerRows = []struct {
	at, name, kind, phase, desc string
}{
	{"2025-09-02 10:14", "0001_bootstrap_retention", "topic.config", "post", "orders and refunds topics: retention off (the history is kept)"},
	{"2025-09-02 10:15", "0002_seed_currencies", "sql", "post", "currencies GBP and EUR"},
	{"2025-09-03 09:02", "0003_stores_uk", "sql", "post", "the UK stores 201-218"},
	{"2025-09-10 11:40", "0004_stores_ie", "sql", "post", "the Irish stores 251-254"},
	{"2025-10-01 08:30", "0005_orders_full", "registry.config", "post", "orders.v2-value: compatibility FULL"},
	{"2025-10-14 13:05", "0006_refunds_full", "registry.config", "post", "refunds.v1-value: compatibility FULL"},
	{"2025-11-20 10:00", "0007_stores_de", "sql", "post", "the German stores 301-306"},
	{"2026-01-12 09:12", "0008_payments_full", "registry.config", "post", "payments.v1-value: compatibility FULL"},
	{"2026-01-12 09:20", "0009_warehouses", "sql", "post", "warehouses MAN1, BHX1, LEJ2 and DUB1 with their stock codes"},
	{"2026-02-03 10:41", "0010_fulfilment_channels", "sql", "post", "fulfilment channels HOME_DELIVERY, STORE_PICKUP, LOCKER, OTHER"},
	{"2026-02-17 08:55", "0011_stores_uk_219_224", "sql", "post", "stores 219-224"},
	{"2026-03-09 14:30", "0012_payments_dlq_retention", "topic.config", "post", "dlq.payments-sink: retention off"},
	{"2026-03-30 07:50", "0013_backfill_daily_currency", "go", "post", "store_daily_totals.currency from the stores (op backfill-daily-currency)"},
	{"2026-04-21 09:10", "0014_stores_ie_255_256", "sql", "post", "stores 255 and 256"},
	{"2026-05-05 10:02", "0015_reindex_dead_letters", "go", "post", "index the dead-letter topics again after the dead_letters migration (op reindex-dead-letters)"},
	{"2026-05-19 08:30", "0016_kiosk_devices_uk_ie", "sql", "post", "kiosks at 201, 205, 214 and 251 (store_devices)"},
	{"2026-06-02 09:45", "0017_stores_nl", "sql", "post", "the Dutch stores 351-354"},
	{"2026-06-16 08:30", "0018_kiosk_devices_de_nl", "sql", "post", "kiosks at 301-304, 351 and 352 (store_devices)"},
	{"2026-07-07 11:20", "0019_orders_json_retention", "topic.config", "post", "orders.json: retention off"},
	{"2026-07-21 10:05", "0020_reason_code_substitution", "sql", "post", "refund reason code SUBSTITUTION"},
	{"2026-08-18 06:12", "0021_orders_sink_seek", "group.seek", "post", "orders-sink back to 2026-08-17T23:00Z after the sink outage (INC-2208)"},
	{"2026-09-01 09:30", "0022_dlq_orders_retention", "topic.config", "post", "dlq.orders-sink: retention off"},
	{"2026-09-22 08:00", "0023_topic_owners", "sql", "post", "topic_owners for the topics on the cluster"},
	{"2026-09-29 15:10", "0024_orders_v2_partitions", "topic.config", "post", "orders.v2: segment settings for the six-partition topic"},
	{"2026-09-30 21:00", "0025_payments_v1_segments", "topic.config", "post", "payments.v1: segment settings"},
	{"2026-10-01 05:30", "0026_rotterdam_stock_code", "sql", "post", "RTM1 takes stock code W03; DUB1 moves to W11 (stock service reissued Dublin under W11)"},
	{"2026-10-06 10:15", "0027_store_212_name", "sql", "post", "store 212 renamed Glasgow Buchanan"},
	{"2026-10-09 07:40", "0028_payments_psp_reference", "sql", "post", "payments: psp_reference index for customer service lookups"},
	{"2026-10-15 09:00", "0029_order_minutes_prototype", "group.seek", "post", "order-minutes prototype: start the group at 2026-10-15T00:00Z (stopped after the dashboard review)"},
	{"2026-10-20 12:30", "0030_reason_code_other", "sql", "post", "refund reason code OTHER"},
	{"2026-10-27 08:10", "0031_dead_letters_consumer_idx", "sql", "post", "dead_letters: analyse after the consumer index"},
	{"2026-11-02 09:00", "0032_stores_closed_on", "sql", "post", "stores.closed_on cleared for 208 (reopened)"},
	{"2026-11-04 08:45", "0033_refunds_replicas", "sql", "post", "refunds-sink: second replica (FIN-2190)"},
	{"2026-11-09 10:05", "0034_finance_export_backfill", "sql", "post", "finance_export_runs: totals of the September runs"},
	{"2026-11-12 13:30", "0035_dlq_payments_config", "topic.config", "post", "dlq.payments-sink: segment settings"},
	{"2026-11-16 08:20", "0036_store_devices_tills", "sql", "post", "till inventory of 209-213 (store_devices)"},
	{"2026-11-17 17:40", "0037_kiosk_cutover_prep", "service.pause", "post", "kiosk cutover prep: pause sy-kiosk-json ahead of the kiosks' move to orders.v2"},
	{"2026-11-18 06:00", "0038_kiosk_devices_avro", "sql", "post", "store_devices: kiosks report on orders.v2 from now"},
	{"2026-11-23 09:15", "0039_reason_code_goodwill", "sql", "post", "refund reason code GOODWILL wording"},
	{"2026-11-27 07:30", "0040_pilot_channel", "sql", "post", "fulfilment channel PARTNER_COURIER for the courier partner pilot at 214 (warehouse ops)"},
	{"2026-11-27 09:40", "0041_pause_store_daily", "service.pause", "post", "pause store-daily (FIN-2231)"},
}

func writePG(w *World, dir string, rng *rand.Rand) error {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	var tables []*tsv
	open := func(name string, cols ...string) *tsv {
		t, err := newTSV(dir, name, cols...)
		if err != nil {
			panic(err)
		}
		tables = append(tables, t)
		return t
	}

	t := open("currencies", "code", "minor_units", "name")
	t.row("EUR", 2, "Euro")
	t.row("GBP", 2, "Pound sterling")

	t = open("reason_codes", "code", "description", "refundable")
	for _, r := range [][2]string{{"DAMAGED", "Item arrived damaged"}, {"NOT_AS_DESCRIBED", "Item not as described"},
		{"LATE", "Delivered after the promised date"}, {"MISSING_ITEM", "Item missing from the order"},
		{"CHANGED_MIND", "Customer changed their mind (returns window)"}, {"PRICE_MATCH", "Price match against a competitor"},
		{"GOODWILL", "Goodwill gesture by customer service"}, {"DUPLICATE_CHARGE", "Customer charged twice by the payment provider"},
		{"SUBSTITUTION", "Substituted item rejected at the door"}, {"OTHER", "Other (see note)"}} {
		t.row(r[0], r[1], true)
	}

	t = open("stores", "id", "name", "city", "country", "timezone", "currency", "opened_on", "closed_on")
	for _, s := range w.stores {
		t.row(s.ID, s.Name, s.City, s.Country, s.ZoneName, s.Currency, s.Opened, nil)
	}

	t = open("warehouses", "id", "name", "city", "country", "timezone", "stock_code")
	for _, wh := range warehouses {
		t.row(wh.ID, wh.Name, wh.City, wh.Country, wh.Zone, wh.Code)
	}

	t = open("fulfilment_channels", "code", "description", "active")
	t.row("HOME_DELIVERY", "Delivered to the customer's address", true)
	t.row("STORE_PICKUP", "Collected at a store", true)
	t.row("LOCKER", "Collected from a parcel locker", true)
	t.row("OTHER", "Taken away at the till or kiosk", true)
	t.row("PARTNER_COURIER", "Delivered by the courier partner from the store", true)

	t = open("store_devices", "device_id", "store_id", "device_type", "installed_on", "removed_on")
	for _, s := range w.stores {
		for i := 1; i <= 4; i++ {
			t.row(fmt.Sprintf("T%s-%02d", s.ID, i), s.ID, "TILL", s.Opened, nil)
		}
		if s.Kiosks {
			on := "2026-05-19"
			if s.Country == "DE" || s.Country == "NL" {
				on = "2026-06-16"
			}
			t.row(fmt.Sprintf("K%s-01", s.ID), s.ID, "KIOSK", on, nil)
			t.row(fmt.Sprintf("K%s-02", s.ID), s.ID, "KIOSK", on, nil)
		}
	}

	t = open("topic_owners", "topic", "owner", "created_by", "created_at")
	for _, o := range [][3]string{{"orders.v2", "streaming-data", "2026-09-29 15:00"}, {"orders.json", "streaming-data", "2025-09-02 10:14"},
		{"refunds.v1", "streaming-data", "2025-09-02 10:14"}, {"payments.v1", "streaming-data", "2025-12-01 09:00"},
		{"dlq.orders-sink", "streaming-data", "2025-09-02 10:14"}, {"dlq.payments-sink", "streaming-data", "2026-03-09 14:30"},
		{"dlq.orders-json-sink", "streaming-data", "2026-05-19 08:30"}, {"shipments.v1", "wms", "2026-09-30 16:00"},
		{"inventory.state", "stock-service", "2025-06-11 12:00"}} {
		at, _ := time.Parse("2006-01-02 15:04", o[2])
		t.row(o[0], o[1], "deploy", at)
	}

	// orders and order_lines, as the two sinks landed them.
	to := open("orders", "order_id", "store_id", "placed_at", "currency", "gross_minor", "fulfilment", "coupon_code", "status",
		"landed_at", "customer_id", "delivery_speed", "source", "src_partition", "src_offset", "schema_id", "device_type",
		"device_id", "firmware", "cancelled_at")
	tl := open("order_lines", "order_id", "line_no", "sku", "qty", "unit_price_minor", "line_total_minor")
	for _, s := range w.landedOrders() {
		status := "placed"
		var cancelledAt any
		if w.cancelledLanded(s) {
			status, cancelledAt = "cancelled", s.Cancelled.True.Truncate(time.Second)
		}
		if s.JSON {
			to.row(s.ID, s.Store.ID, s.True.Truncate(time.Second), s.Store.Currency, s.Total, "OTHER", nil, status, s.Broker.Add(1500*time.Millisecond),
				nil, "STANDARD", "kiosk-json", nil, nil, nil, "KIOSK", s.Device, nil, cancelledAt)
		} else {
			var devType, devID, fw any
			if s.Writer == idOrdersV4 || s.Writer == idPilot {
				devType, devID = s.Channel, s.Device
				if s.Firmware != "" {
					fw = s.Firmware
				}
			}
			speed := s.Speed
			customer := s.Customer
			if s.Writer == idOrdersV1 || s.Writer == idOrdersV2 {
				speed = "STANDARD"
			}
			if s.Writer == idOrdersV1 {
				customer = nil
			}
			to.row(s.ID, s.Store.ID, s.Occurred.Truncate(time.Millisecond), s.Store.Currency, s.Total, s.Fulfil, s.Coupon, status,
				s.Broker.Add(800*time.Millisecond), customer, speed, "avro", s.Partition, s.Offset, s.Writer, devType, devID, fw, nil)
		}
		for i, l := range s.Lines {
			tl.row(s.ID, i+1, l.SKU, l.Qty, l.Unit, l.Total)
		}
	}

	// refunds: each once, then the rows written twice, in the order sy-refunds wrote them.
	tr := open("refunds", "id", "refund_id", "order_id", "amount_minor", "currency", "reason_code", "created_at", "landed_at", "note", "initiated_by")
	ordered := append([]*Refund{}, w.refunds...)
	sort.Slice(ordered, func(i, j int) bool { return ordered[i].Broker.Before(ordered[j].Broker) })
	id := 0
	for _, r := range ordered {
		id++
		tr.row(id, r.ID, r.OrderID, r.Amount, r.Currency, r.Reason, r.Created, r.Broker.Add(2*time.Second), r.Note, r.By)
	}
	for _, r := range w.dups {
		id++
		tr.row(id, r.ID, r.OrderID, r.Amount, r.Currency, r.Reason, r.Created, r.Broker.Add(9*time.Second), r.Note, r.By)
	}

	tp := open("payments", "payment_id", "order_id", "amount_minor", "currency", "method", "status", "occurred_at", "landed_at",
		"psp_reference", "card_scheme", "three_ds")
	for _, p := range w.payments {
		if p.Bad {
			continue
		}
		tp.row(p.PaymentID, p.OrderID, p.AmountMinor, p.Currency, p.Method, p.Status, p.OccurredAt, p.Broker.Add(time.Second),
			p.PSPReference, p.CardScheme, p.ThreeDS)
	}

	td := open("store_daily_totals", "store_id", "day", "orders", "gross_minor", "updated_at", "currency")
	prod := w.dailyProduction()
	for _, k := range sortedDayKeys(prod) {
		v := prod[k]
		updated, _ := time.Parse(time.DateOnly, k.day)
		td.row(k.store, k.day, v.orders, v.gross, updated.Add(47*time.Hour), w.storeOf(k.store).Currency)
	}

	tdl := open("dead_letters", "dlq_topic", "dlq_partition", "dlq_offset", "origin_topic", "origin_partition", "origin_offset",
		"reason", "error", "consumer", "dead_at", "indexed_at", "envelope")
	for _, l := range w.letters {
		var deadAt any = l.deadAt
		if l.envelope == 1 {
			deadAt = l.deadAt.Truncate(time.Millisecond)
		}
		tdl.row(l.topic, 0, l.offset, l.originTopic, l.originPartition, l.originOffset, l.reason, l.err, l.consumer, deadAt,
			l.deadAt.Add(3*time.Second), l.envelope)
	}

	tops := open("ops_applied", "number", "name", "kind", "phase", "description", "checksum", "applied_at", "applied_by")
	for i, r := range ledgerRows {
		at, _ := time.Parse("2006-01-02 15:04", r.at)
		tops.row(i+1, r.name, r.kind, r.phase, r.desc, fmt.Sprintf("%064x", rng.Uint64())[:64], at, "deploy")
	}

	ts := open("service_state", "service", "paused", "changed_by", "changed_at")
	ts.row("sy-kiosk-json", true, "0037_kiosk_cutover_prep", jsonStopped)
	ts.row("sy-daily", true, "0041_pause_store_daily", dailyPaused)

	tra := open("replay_audit", "id", "requested_at", "requested_by", "group_id", "topic", "from_spec", "start_offsets", "note")
	payStart := map[string]string{}
	for p := int32(0); p < w.paymentsSt.parts; p++ {
		payStart[fmt.Sprint(p)] = fmt.Sprint(w.paymentsSt.offsetAt(p, time.Date(2026, 10, 8, 0, 0, 0, 0, time.UTC)))
	}
	tra.row(1, time.Date(2026, 10, 9, 7, 52, 0, 0, time.UTC), "streaming-oncall", "payments-sink", "payments.v1",
		"2026-10-08T00:00:00Z", jsonInts(payStart), "land payments again after the psp_reference change")
	dailyStart := map[string]string{}
	for p, o := range w.replayStart {
		dailyStart[fmt.Sprint(p)] = fmt.Sprint(o)
	}
	tra.row(2, replayAt, "finance-ops", "store-daily", "orders.v2", "2026-11-20T00:00:00Z", jsonInts(dailyStart),
		"pick up the rounding fix (FIN-2207)")

	if err := writeExports(w, open("finance_export_runs", "run_id", "day", "run_at", "file_path", "file_sha256", "order_count",
		"refund_count", "orders_gross", "refunds_total", "daily_gross"), prod, rng); err != nil {
		return err
	}

	var load strings.Builder
	load.WriteString("-- Production history, loaded after the base migrations (sy-prodgen).\nSET search_path = sy;\n")
	for _, t := range tables {
		if err := t.close(); err != nil {
			return err
		}
		fmt.Fprintf(&load, "\\copy %s (%s) FROM '%s.tsv'\n", t.name, strings.Join(t.cols, ", "), t.name)
	}
	load.WriteString("SELECT setval(pg_get_serial_sequence('sy.refunds', 'id'), (SELECT max(id) FROM sy.refunds));\n")
	load.WriteString("SELECT setval(pg_get_serial_sequence('sy.replay_audit', 'id'), (SELECT max(id) FROM sy.replay_audit));\n")
	load.WriteString("SELECT setval(pg_get_serial_sequence('sy.finance_export_runs', 'run_id'), (SELECT max(run_id) FROM sy.finance_export_runs));\n")
	load.WriteString("ANALYZE;\n")
	return os.WriteFile(filepath.Join(dir, "load.sql"), []byte(load.String()), 0o644)
}

func jsonInts(m map[string]string) string {
	keys := sortedKeys(m)
	var parts []string
	for _, k := range keys {
		parts = append(parts, fmt.Sprintf("%q: %s", k, m[k]))
	}
	return "{" + strings.Join(parts, ", ") + "}"
}

func sortedDayKeys(m map[dayKey]*dayTotal) []dayKey {
	out := make([]dayKey, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].store != out[j].store {
			return out[i].store < out[j].store
		}
		return out[i].day < out[j].day
	})
	return out
}

// writeExports writes finance_export_runs: one run per day the morning after, and the re-runs of
// the 20th-26th that finance made after the replay on the 27th.
func writeExports(w *World, t *tsv, prod map[dayKey]*dayTotal, rng *rand.Rand) error {
	truth := w.dailyTruth()
	landed := w.landedOrders()
	type agg struct {
		orders int
		gross  map[string]int64
	}
	ordersByDay := map[string]*agg{}
	for _, s := range landed {
		if w.cancelledLanded(s) {
			continue
		}
		at := s.Occurred
		if s.JSON {
			at = s.True
		}
		d := localDay(s.Store, at)
		a := ordersByDay[d]
		if a == nil {
			a = &agg{gross: map[string]int64{}}
			ordersByDay[d] = a
		}
		a.orders++
		a.gross[s.Store.Currency] += s.Total
	}
	refundsByDay := map[string]*agg{}
	addRefund := func(r *Refund) {
		d := r.Created.UTC().Format(time.DateOnly)
		a := refundsByDay[d]
		if a == nil {
			a = &agg{gross: map[string]int64{}}
			refundsByDay[d] = a
		}
		a.orders++
		a.gross[r.Currency] += r.Amount
	}
	for _, r := range w.refunds {
		addRefund(r)
	}
	for _, r := range w.dups {
		addRefund(r)
	}
	daily := func(m map[dayKey]*dayTotal, day string) map[string]int64 {
		out := map[string]int64{}
		for k, v := range m {
			if k.day == day {
				out[w.storeOf(k.store).Currency] += v.gross
			}
		}
		return out
	}
	runID := 0
	type run struct {
		day   string
		at    time.Time
		daily map[string]int64
	}
	var runs []run
	for d := start; d.Before(time.Date(2026, 11, 30, 0, 0, 0, 0, time.UTC)); d = d.AddDate(0, 0, 1) {
		day := d.Format(time.DateOnly)
		at := d.AddDate(0, 0, 1).Add(6 * time.Hour)
		var dg map[string]int64
		switch {
		case d.Before(replayFrom):
			dg = daily(prod, day)
		case d.Before(time.Date(2026, 11, 27, 0, 0, 0, 0, time.UTC)):
			dg = daily(truth, day) // the run of the morning after, before the replay
		case day == "2026-11-27":
			dg = daily(prod, day)
		default:
			dg = map[string]int64{} // store-daily paused: no rows
		}
		runs = append(runs, run{day, at, dg})
	}
	for d := replayFrom; d.Before(time.Date(2026, 11, 27, 0, 0, 0, 0, time.UTC)); d = d.AddDate(0, 0, 1) {
		day := d.Format(time.DateOnly)
		runs = append(runs, run{day, time.Date(2026, 11, 27, 9, 20, 0, 0, time.UTC).Add(time.Duration(d.Day()-20) * time.Minute), daily(prod, day)})
	}
	sort.SliceStable(runs, func(i, j int) bool { return runs[i].at.Before(runs[j].at) })
	for _, r := range runs {
		runID++
		o := ordersByDay[r.day]
		if o == nil {
			o = &agg{gross: map[string]int64{}}
		}
		rf := refundsByDay[r.day]
		if rf == nil {
			rf = &agg{gross: map[string]int64{}}
		}
		t.row(runID, r.day, r.at, fmt.Sprintf("%s/run-%d.csv", r.day, runID), fmt.Sprintf("%016x%016x%016x%016x", rng.Uint64(), rng.Uint64(), rng.Uint64(), rng.Uint64()),
			o.orders, rf.orders, o.gross, rf.gross, r.daily)
	}
	return nil
}
