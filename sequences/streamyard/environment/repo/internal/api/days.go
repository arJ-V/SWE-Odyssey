package api

// One day across the stores: the store-local daily totals (store_daily_totals, sy-daily) of every
// store for one date, for the operations dashboard's "yesterday" board.
//
//	GET /v1/days/{day}?country=&currency=
//
// A store's day is its own local date (ADR 0004), so one date covers different UTC spans at
// stores in different zones; the totals are what sy-daily holds for that local date, as
// /v1/stores/{id}/days serves them one store at a time. Stores are listed in id order. Every
// store the directory has open on the day is listed, with "reported": false and zero totals when
// it has no row for the day (a store that took no orders, or a day the sink has not reached).
// Sums are per currency; amounts in different currencies are never added together.

import (
	"net/http"
	"strings"

	"streamyard/pkg/eventtime"
	"streamyard/pkg/stores"
)

// storeDay is one store's total for the day.
type storeDay struct {
	StoreID    string `json:"store_id"`
	Name       string `json:"name"`
	Country    string `json:"country"`
	Timezone   string `json:"timezone"`
	Reported   bool   `json:"reported"`
	Orders     int    `json:"orders"`
	GrossMinor int64  `json:"gross_minor"`
	Currency   string `json:"currency"`
}

// openOn reports whether a store was open on a local date: opened on or before it, and not
// closed on or before it (closed_on is the first day it no longer trades).
func openOn(st stores.Store, day eventtime.Day) bool {
	d := day.Date()
	if st.OpenedOn.After(d) {
		return false
	}
	if st.ClosedOn != nil && !st.ClosedOn.After(d) {
		return false
	}
	return true
}

func (s *Server) dayAcrossStores(r *http.Request) (any, error) {
	day, err := eventtime.ParseDay(r.PathValue("day"))
	if err != nil {
		return nil, badRequest("day must be a date (2006-01-02)")
	}
	q := r.URL.Query()
	country := strings.ToUpper(strings.TrimSpace(q.Get("country")))
	if country != "" && (len(country) != 2 || country[0] < 'A' || country[0] > 'Z' || country[1] < 'A' || country[1] > 'Z') {
		return nil, badRequest("country must be a two-letter code (like GB)")
	}
	currency := strings.TrimSpace(q.Get("currency"))
	if currency != "" && !isCurrency(currency) {
		return nil, badRequest("currency must be an ISO 4217 code (like EUR)")
	}

	rows, err := s.Pool.Query(r.Context(), `SELECT store_id, orders, gross_minor, currency
FROM store_daily_totals WHERE day = $1`, day.Date())
	if err != nil {
		return nil, err
	}
	type row struct {
		orders   int
		gross    int64
		currency *string
	}
	have := map[string]row{}
	for rows.Next() {
		var id string
		var x row
		if err := rows.Scan(&id, &x.orders, &x.gross, &x.currency); err != nil {
			rows.Close()
			return nil, err
		}
		have[id] = x
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}

	out := []storeDay{}
	reported := 0
	totals := map[string]map[string]int64{} // currency -> orders, gross_minor
	for _, st := range s.Dir.Stores() {
		x, ok := have[st.ID]
		if !ok && !openOn(st, day) {
			continue
		}
		if country != "" && st.Country != country {
			continue
		}
		d := storeDay{StoreID: st.ID, Name: st.Name, Country: st.Country, Timezone: st.Timezone, Currency: st.Currency}
		if ok {
			d.Reported, d.Orders, d.GrossMinor = true, x.orders, x.gross
			if x.currency != nil {
				d.Currency = *x.currency
			}
		}
		if currency != "" && d.Currency != currency {
			continue
		}
		out = append(out, d)
		if !d.Reported {
			continue
		}
		reported++
		t := totals[d.Currency]
		if t == nil {
			t = map[string]int64{"orders": 0, "gross_minor": 0}
			totals[d.Currency] = t
		}
		t["orders"] += int64(d.Orders)
		t["gross_minor"] += d.GrossMinor
	}
	return map[string]any{
		"day": day.String(), "stores": out, "stores_listed": len(out), "stores_reported": reported, "totals": totals,
	}, nil
}
