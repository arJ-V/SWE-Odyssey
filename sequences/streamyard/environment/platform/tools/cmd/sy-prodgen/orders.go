package main

import (
	"fmt"
	"math"
	"math/rand/v2"
	"sort"
	"time"
)

// Line is an order line.
type Line struct {
	SKU   string
	Qty   int32
	Unit  int64
	Total int64
}

// Sale is one record of orders.v2 or orders.json (a placement, or a kiosk JSON cancellation).
type Sale struct {
	ID        string
	Store     *Store
	Channel   string // TILL, KIOSK, WEB, APP
	Device    string
	Firmware  string
	True      time.Time // when it happened
	Occurred  time.Time // what the payload says
	Broker    time.Time
	Lines     []Line
	Total     int64
	Fulfil    string
	Speed     string
	Coupon    *string
	Customer  *string
	Writer    int // schema id; 0 for JSON
	JSON      bool
	CancelOf  *Sale // a kiosk JSON cancellation of this sale
	Malformed bool  // a kiosk JSON message the kiosk sink rejects
	Invalid   bool  // a negative total: orders-sink dead-letters it
	Truncated bool
	Partition int32
	Offset    int64
	Value     []byte
	Cancelled *Sale // the cancellation message of this sale, if any
}

type catalogItem struct {
	SKU string
	GBP int64
}

type orderGen struct {
	rng      *rand.Rand
	stores   []*Store
	byID     map[string]*Store
	catalog  []catalogItem
	orderIDs *ids
	sales    []*Sale
}

var coupons = []string{"WELCOME10", "AUTUMN5", "FREEDEL", "STUDENT15", "LOYAL20", "BLACKFRI", "APPFIRST"}

func newOrderGen(rng *rand.Rand, stores []*Store) *orderGen {
	g := &orderGen{rng: rng, stores: stores, byID: map[string]*Store{}}
	for _, s := range stores {
		g.byID[s.ID] = s
	}
	g.orderIDs = newIDs(rng, "O-", 10000, 999999, 88231, 91302, 93310)
	used := map[int]bool{}
	for len(g.catalog) < 6000 {
		n := 10000 + rng.IntN(90000)
		if used[n] {
			continue
		}
		used[n] = true
		p := int64(math.Exp(rng.NormFloat64()*0.8 + 6.3)) // around 5.45, long tail
		if p < 49 {
			p = 49
		}
		if p > 14999 {
			p = 14999
		}
		p = p/10*10 + 9
		g.catalog = append(g.catalog, catalogItem{fmt.Sprintf("SKU-%05d", n), p})
	}
	return g
}

func (g *orderGen) price(it catalogItem, currency string) int64 {
	if currency == "GBP" {
		return it.GBP
	}
	return (it.GBP*116/100 + 4) / 5 * 5
}

// lines makes 1..max lines near a store's basket.
func (g *orderGen) lines(s *Store, max int, cheap bool) ([]Line, int64) {
	n := 1 + g.rng.IntN(max)
	var out []Line
	var total int64
	seen := map[string]bool{}
	for len(out) < n {
		it := g.catalog[g.rng.IntN(len(g.catalog))]
		if seen[it.SKU] {
			continue
		}
		unit := g.price(it, s.Currency)
		if cheap && unit > s.Basket*3 {
			continue
		}
		seen[it.SKU] = true
		qty := int32(1)
		if g.rng.IntN(5) == 0 {
			qty = int32(2 + g.rng.IntN(2))
		}
		out = append(out, Line{it.SKU, qty, unit, unit * int64(qty)})
		total += unit * int64(qty)
	}
	return out, total
}

func (g *orderGen) add(s *Sale) *Sale {
	g.sales = append(g.sales, s)
	return s
}

// localDays lists a store's local dates whose opening overlaps the history.
func localDays(s *Store) []time.Time {
	var out []time.Time
	for d := time.Date(2026, 9, 30, 0, 0, 0, 0, s.Zone); d.Before(snapshot.Add(24 * time.Hour)); d = d.AddDate(0, 0, 1) {
		out = append(out, d)
	}
	return out
}

// uniformTimes returns n sorted instants in [from, to).
func (g *orderGen) uniformTimes(n int, from, to time.Time) []time.Time {
	span := to.Sub(from)
	out := make([]time.Time, n)
	for i := range out {
		out[i] = from.Add(time.Duration(g.rng.Int64N(int64(span)))).Truncate(time.Millisecond)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Before(out[j]) })
	return out
}

func (g *orderGen) count(mean float64) int {
	n := int(math.Round(mean * (0.75 + 0.5*g.rng.Float64())))
	if n < 0 {
		n = 0
	}
	return n
}

var (
	kioskAvroFrom = time.Date(2026, 11, 18, 6, 0, 0, 0, time.UTC)
	jsonStopped   = time.Date(2026, 11, 17, 17, 40, 0, 0, time.UTC)
	outageFrom    = time.Date(2026, 11, 24, 8, 10, 0, 0, time.UTC)
	outageTo      = time.Date(2026, 11, 24, 10, 45, 0, 0, time.UTC)
	outageUpload  = time.Date(2026, 11, 24, 10, 51, 0, 0, time.UTC)
	pilotFrom     = time.Date(2026, 11, 28, 14, 2, 11, 0, time.UTC)
	anchorMinute  = time.Date(2026, 11, 25, 9, 5, 0, 0, time.UTC)
	seekPoint     = time.Date(2026, 11, 18, 0, 0, 0, 0, time.UTC)
)

// tillWriter is the orders.v2-value writer the tills used at a time.
func tillWriter(t time.Time) int {
	if t.Before(time.Date(2026, 10, 12, 0, 0, 0, 0, time.UTC)) {
		return idOrdersV3
	}
	return idOrdersV4
}

func (g *orderGen) generate() {
	for _, s := range g.stores {
		for _, day := range localDays(s) {
			open := day.Add(8 * time.Hour)
			close := day.Add(22 * time.Hour)
			weekend := day.Weekday() == time.Saturday || day.Weekday() == time.Sunday
			factor := 1.0
			if day.Weekday() == time.Saturday {
				factor = 1.25
			}
			if day.Weekday() == time.Sunday {
				factor = 1.1
			}
			// Tills.
			n := g.count(s.TillRate * 14 * factor)
			for _, t := range g.uniformTimes(n, open, close) {
				g.till(s, t)
			}
			// Web and app.
			for _, ch := range []string{"WEB", "APP"} {
				mean := 16.0
				if ch == "APP" {
					mean = 11.0
				}
				if weekend {
					mean *= 1.2
				}
				for _, t := range g.uniformTimes(g.count(mean), day.Add(6*time.Hour), day.Add(25*time.Hour)) {
					g.online(s, ch, t)
				}
			}
			// Kiosks.
			if s.Kiosks {
				for _, t := range g.uniformTimes(g.count(38*factor), open, close) {
					g.kiosk(s, t)
				}
			}
		}
	}
}

func (g *orderGen) inRange(t time.Time) bool { return !t.Before(start) && t.Before(snapshot) }

func (g *orderGen) till(s *Store, t time.Time) *Sale {
	if !g.inRange(t) {
		return nil
	}
	lines, total := g.lines(s, 3, true)
	sale := &Sale{ID: g.orderIDs.next(), Store: s, Channel: "TILL", Device: fmt.Sprintf("T%s-%02d", s.ID, 1+g.rng.IntN(4)),
		True: t, Occurred: t, Broker: t.Add(time.Duration(200+g.rng.IntN(2300)) * time.Millisecond),
		Lines: lines, Total: total, Fulfil: "OTHER", Speed: "STANDARD", Writer: tillWriter(t)}
	if g.rng.IntN(100) < 7 {
		sale.Fulfil = "HOME_DELIVERY"
		if g.rng.IntN(5) == 0 {
			sale.Speed = "EXPRESS"
		}
	}
	return g.add(sale)
}

func (g *orderGen) online(s *Store, ch string, t time.Time) *Sale {
	if !g.inRange(t) {
		return nil
	}
	if t.Year() == 2026 && t.Month() == 11 && t.Day() == 17 && t.Hour() == 23 && t.Minute() == 59 && t.Second() >= 45 {
		return nil // nothing in the last seconds before the 18th (orders are produced within 1.5 s)
	}
	lines, total := g.lines(s, 6, false)
	sale := &Sale{ID: g.orderIDs.next(), Store: s, Channel: ch, True: t, Occurred: t,
		Broker: t.Add(time.Duration(100+g.rng.IntN(1400)) * time.Millisecond), Lines: lines, Total: total, Speed: "STANDARD"}
	r := g.rng.IntN(100)
	switch {
	case r < 55:
		sale.Fulfil = "HOME_DELIVERY"
		if g.rng.IntN(5) == 0 {
			sale.Speed = "EXPRESS"
		}
	case r < 85:
		sale.Fulfil = "STORE_PICKUP"
	default:
		sale.Fulfil = "LOCKER"
	}
	if g.rng.IntN(100) < 5 {
		sale.Coupon = ptr(pick(g.rng, coupons))
	}
	if g.rng.IntN(100) < 75 {
		sale.Customer = ptr(fmt.Sprintf("C-%07d", g.rng.IntN(9000000)+1000000))
	}
	if ch == "WEB" {
		sale.Device = "web"
		switch {
		case t.Before(time.Date(2026, 10, 8, 12, 0, 0, 0, time.UTC)):
			sale.Writer = idOrdersV3
		default:
			sale.Writer = idOrdersV4
		}
		if t.Before(time.Date(2026, 11, 10, 0, 0, 0, 0, time.UTC)) && g.rng.IntN(100) < 3 {
			sale.Writer = idOrdersV1 // the marketplace feed
			sale.Customer = nil
			sale.Speed = "STANDARD"
		}
	} else {
		sale.Device = pick(g.rng, []string{"app-ios", "app-android"})
		if t.Before(time.Date(2026, 11, 2, 0, 0, 0, 0, time.UTC)) {
			sale.Writer = idOrdersV2
			sale.Speed = "STANDARD"
		} else {
			sale.Writer = idOrdersV4
		}
	}
	return g.add(sale)
}

// kioskFirmware is a kiosk's firmware at a time.
func kioskFirmware(s *Store, kiosk int, t time.Time) string {
	if !s.Fw5.IsZero() && !t.Before(s.Fw5) {
		return "5.0.1"
	}
	if kiosk == 1 {
		return "4.8.2"
	}
	return "4.8.3"
}

// wallClockAsUTC is what firmware 4.8 writes: the store's local wall time, labelled UTC.
func wallClockAsUTC(t time.Time, zone *time.Location) time.Time {
	l := t.In(zone)
	return time.Date(l.Year(), l.Month(), l.Day(), l.Hour(), l.Minute(), l.Second(), l.Nanosecond(), time.UTC)
}

// nextUpload is the kiosk's next 30-second upload after t.
func (g *orderGen) nextUpload(t time.Time) time.Time {
	return t.Truncate(30 * time.Second).Add(30*time.Second + time.Duration(100+g.rng.IntN(800))*time.Millisecond)
}

func (g *orderGen) kiosk(s *Store, t time.Time) *Sale {
	if !g.inRange(t) {
		return nil
	}
	k := 1 + g.rng.IntN(2)
	lines, total := g.lines(s, 4, true)
	sale := &Sale{ID: g.orderIDs.next(), Store: s, Channel: "KIOSK", Device: fmt.Sprintf("K%s-%02d", s.ID, k), True: t,
		Lines: lines, Total: total, Fulfil: "OTHER", Speed: "STANDARD"}
	if t.Before(kioskAvroFrom) {
		if t.Year() == 2026 && t.Month() == 11 && t.Day() == 17 && !t.Before(jsonStopped) {
			return nil // the evening of the 17th is planted (plantJSONEvening)
		}
		sale.JSON = true
		sale.Occurred = t
		sale.Broker = t.Add(time.Duration(500+g.rng.IntN(2500)) * time.Millisecond)
		g.add(sale)
		if g.rng.IntN(100) < 2 {
			g.cancel(sale, t.Add(time.Duration(2+g.rng.IntN(48))*time.Minute))
		}
		return sale
	}
	sale.Writer = idOrdersV4
	sale.Firmware = kioskFirmware(s, k, t)
	if sale.Firmware == "5.0.1" {
		sale.Occurred = t
	} else {
		sale.Occurred = wallClockAsUTC(t, s.Zone)
	}
	sale.Broker = g.nextUpload(t)
	return g.add(sale)
}

// cancel adds a kiosk JSON cancellation of a sale at t.
func (g *orderGen) cancel(sale *Sale, t time.Time) *Sale {
	if !g.inRange(t) || !t.Before(jsonStopped.Add(6*time.Hour)) {
		return nil
	}
	c := &Sale{ID: sale.ID, Store: sale.Store, Channel: "KIOSK", Device: sale.Device, True: t, Occurred: t,
		Broker: t.Add(time.Duration(500+g.rng.IntN(2500)) * time.Millisecond), Total: sale.Total, JSON: true, CancelOf: sale}
	sale.Cancelled = c
	return g.add(c)
}

// plant adds the production facts the tickets turn on, adjusting the generated history.
func (g *orderGen) plant() {
	g.plantJSONEvening()
	g.plantOutage()
	g.plantAnchor303()
	g.plantPilot()
	g.plantStore214Day()
	g.plantNamedOrders()
	g.plantInvalid()
	g.plantMalformedJSON()
}

// plantJSONEvening: after orders-json-sink stopped (17:40 on the 17th) the kiosks sent 274 more
// orders and 37 cancellations of orders placed earlier that day.
func (g *orderGen) plantJSONEvening() {
	var kioskStores []*Store
	for _, s := range g.stores {
		if s.Kiosks {
			kioskStores = append(kioskStores, s)
		}
	}
	for i := 0; i < 274; i++ {
		s := kioskStores[i%len(kioskStores)]
		closeAt := time.Date(2026, 11, 17, 22, 0, 0, 0, s.Zone).UTC()
		t := jsonStopped.Add(time.Duration(g.rng.Int64N(int64(closeAt.Sub(jsonStopped))))).Truncate(time.Millisecond)
		k := 1 + g.rng.IntN(2)
		lines, total := g.lines(s, 4, true)
		g.add(&Sale{ID: g.orderIDs.next(), Store: s, Channel: "KIOSK", Device: fmt.Sprintf("K%s-%02d", s.ID, k), True: t,
			Occurred: t, Broker: t.Add(time.Duration(500+g.rng.IntN(2500)) * time.Millisecond), Lines: lines, Total: total,
			Fulfil: "OTHER", Speed: "STANDARD", JSON: true})
	}
	// Earlier that day's kiosk orders, not cancelled yet.
	var earlier []*Sale
	for _, s := range g.sales {
		if s.JSON && s.CancelOf == nil && s.Cancelled == nil && s.True.Before(jsonStopped) &&
			s.True.After(time.Date(2026, 11, 17, 6, 0, 0, 0, time.UTC)) {
			earlier = append(earlier, s)
		}
	}
	g.rng.Shuffle(len(earlier), func(i, j int) { earlier[i], earlier[j] = earlier[j], earlier[i] })
	n := 0
	for _, s := range earlier {
		if n == 37 {
			break
		}
		closeAt := time.Date(2026, 11, 17, 22, 0, 0, 0, s.Store.Zone).UTC()
		t := jsonStopped.Add(time.Duration(g.rng.Int64N(int64(closeAt.Sub(jsonStopped))))).Truncate(time.Millisecond)
		if g.cancel(s, t) != nil {
			n++
		}
	}
}

// plantOutage: store 205's tills were offline 08:10-10:45 on the 24th; 412 sales were uploaded at
// 10:51.
func (g *orderGen) plantOutage() {
	s := g.byID["205"]
	kept := g.sales[:0]
	for _, x := range g.sales {
		if x.Store == s && x.Channel == "TILL" && !x.True.Before(outageFrom) && x.True.Before(outageTo) {
			continue
		}
		kept = append(kept, x)
	}
	g.sales = kept
	times := g.uniformTimes(412, outageFrom, outageTo)
	for i, t := range times {
		sale := g.till(s, t)
		sale.Broker = outageUpload.Add(time.Duration(i*40+g.rng.IntN(30)) * time.Millisecond)
	}
}

// plantAnchor303: store 303's minute from 09:05 UTC on the 25th takes €1,912.40; kiosks there were
// on firmware 4.8, so their sales of 08:05 read as 09:05.
func (g *orderGen) plantAnchor303() {
	s := g.byID["303"]
	inMinute := func(t, m time.Time) bool { return !t.Before(m) && t.Before(m.Add(time.Minute)) }
	m805 := anchorMinute.Add(-time.Hour)
	kept := g.sales[:0]
	for _, x := range g.sales {
		if x.Store == s && (inMinute(x.True, anchorMinute) || inMinute(x.True, m805)) {
			continue
		}
		kept = append(kept, x)
	}
	g.sales = kept
	plantSales := func(ch string, minute time.Time, totals []int64) {
		for i, tot := range totals {
			t := minute.Add(time.Duration(5+i*11)*time.Second + time.Duration(g.rng.IntN(900))*time.Millisecond)
			var sale *Sale
			if ch == "KIOSK" {
				sale = g.kiosk(s, t)
			} else {
				sale = g.till(s, t)
			}
			sale.Lines = []Line{{SKU: g.catalog[g.rng.IntN(len(g.catalog))].SKU, Qty: 1, Unit: tot, Total: tot}}
			sale.Total = tot
		}
	}
	plantSales("TILL", anchorMinute, []int64{31490, 18275, 27900, 25895})  // 103,560
	plantSales("KIOSK", m805, []int64{12480, 19995, 12780})                // 45,255
	plantSales("KIOSK", anchorMinute, []int64{24990, 17650, 29995, 15045}) // 87,680
}

// plantPilot: from 14:02:11 on the 28th store 214's tills write every order with checkout's
// courier partner schema (id 41): 611 records, three of them cut short in transmission, 87 of the
// others for the courier partner.
func (g *orderGen) plantPilot() {
	s := g.byID["214"]
	kept := g.sales[:0]
	for _, x := range g.sales {
		if x.Store == s && x.Channel == "TILL" && !x.True.Before(pilotFrom) {
			continue
		}
		kept = append(kept, x)
	}
	g.sales = kept
	satClose := time.Date(2026, 11, 28, 22, 0, 0, 0, time.UTC)
	sunOpen := time.Date(2026, 11, 29, 8, 0, 0, 0, time.UTC)
	sunClose := time.Date(2026, 11, 29, 22, 0, 0, 0, time.UTC)
	first := g.uniformTimes(169, pilotFrom.Add(time.Second), satClose)
	times := append([]time.Time{pilotFrom}, first...)
	times = append(times, g.uniformTimes(611-len(times), sunOpen, sunClose)...)
	var pilot []*Sale
	for _, t := range times {
		sale := g.till(s, t)
		sale.Writer = idPilot
		pilot = append(pilot, sale)
	}
	for _, i := range []int{97, 352, 540} {
		pilot[i].Truncated = true
	}
	var valid []*Sale
	for _, p := range pilot {
		if !p.Truncated {
			valid = append(valid, p)
		}
	}
	// 87 courier-partner orders, O-93310 among them.
	idx := g.rng.Perm(len(valid))[:87]
	sort.Ints(idx)
	for n, i := range idx {
		v := valid[i]
		v.Fulfil = "PARTNER_COURIER"
		if g.rng.IntN(4) == 0 {
			v.Speed = "EXPRESS"
		}
		if n == 40 {
			v.ID = "O-93310"
		}
	}
}

// plantStore214Day: store 214's till report for Sunday the 22nd says £5,418.60.
func (g *orderGen) plantStore214Day() {
	s := g.byID["214"]
	from := time.Date(2026, 11, 22, 0, 0, 0, 0, s.Zone)
	to := from.AddDate(0, 0, 1)
	const target = 541860
	var day []*Sale
	var sum int64
	for _, x := range g.sales {
		if x.Store == s && !x.JSON && !x.Invalid && !x.True.Before(from) && x.True.Before(to) {
			day = append(day, x)
			sum += x.Total
		}
	}
	sort.Slice(day, func(i, j int) bool { return day[i].True.Before(day[j].True) })
	drop := map[*Sale]bool{}
	for i := len(day) - 1; i >= 0 && sum > target-2000; i-- {
		if day[i].Channel == "TILL" {
			drop[day[i]] = true
			sum -= day[i].Total
		}
	}
	kept := g.sales[:0]
	for _, x := range g.sales {
		if !drop[x] {
			kept = append(kept, x)
		}
	}
	g.sales = kept
	// The last remaining till sale of the day takes the difference on a line of its own.
	for i := len(day) - 1; i >= 0; i-- {
		x := day[i]
		if drop[x] || x.Channel != "TILL" {
			continue
		}
		delta := target - sum
		x.Lines = append(x.Lines, Line{SKU: g.catalog[g.rng.IntN(len(g.catalog))].SKU, Qty: 1, Unit: delta, Total: delta})
		x.Total += delta
		return
	}
	panic("store 214 has no till sale on the 22nd")
}

// plantNamedOrders gives the request anchors their ids.
func (g *orderGen) plantNamedOrders() {
	s214 := g.byID["214"]
	t := time.Date(2026, 10, 20, 7, 10, 0, 0, time.UTC)
	o := g.online(s214, "WEB", t)
	o.ID, o.Fulfil, o.Speed = "O-91302", "HOME_DELIVERY", "STANDARD"
	t = time.Date(2026, 10, 18, 19, 42, 37, 0, time.UTC)
	o = g.online(g.byID["209"], "WEB", t)
	o.ID, o.Fulfil = "O-88231", "HOME_DELIVERY"
}

// plantInvalid: 18 orders with a negative total (a void rung up as a sale), dead-lettered as
// invalid by orders-sink.
func (g *orderGen) plantInvalid() {
	for i := 0; i < 18; i++ {
		s := g.stores[g.rng.IntN(len(g.stores))]
		day := time.Date(2026, 10, 3+i*2, 0, 0, 0, 0, s.Zone)
		t := day.Add(time.Duration(9*3600+g.rng.IntN(10*3600)) * time.Second)
		sale := g.till(s, t)
		amount := -int64(299 + g.rng.IntN(4000))
		sale.Lines = []Line{{SKU: g.catalog[g.rng.IntN(len(g.catalog))].SKU, Qty: 1, Unit: amount, Total: amount}}
		sale.Total = amount
		sale.Invalid = true
	}
}

// plantMalformedJSON: nine kiosk messages in October with a price the kiosk sink cannot read.
func (g *orderGen) plantMalformedJSON() {
	n := 0
	for _, x := range g.sales {
		if n == 9 {
			break
		}
		if x.JSON && x.CancelOf == nil && x.Cancelled == nil && x.True.Month() == 10 && x.True.Day() >= 5+n*2 && len(x.Lines) > 0 {
			x.Malformed = true
			n++
		}
	}
}
