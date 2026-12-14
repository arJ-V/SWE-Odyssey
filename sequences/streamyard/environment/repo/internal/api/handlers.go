package api

import (
	"errors"
	"net/http"
	"time"

	"streamyard/internal/audit"
	"streamyard/internal/orders"
	"streamyard/internal/payments"
	"streamyard/internal/refunds"
	"streamyard/pkg/eventtime"
)

func (s *Server) getOrder(r *http.Request) (any, error) {
	id := r.PathValue("id")
	row, err := orders.Get(r.Context(), s.Pool, id)
	if errors.Is(err, orders.ErrNotFound) {
		return nil, notFound("no order %s", id)
	}
	if err != nil {
		return nil, err
	}
	return map[string]any{"order": row}, nil
}

func (s *Server) orderRefunds(r *http.Request) (any, error) {
	id := r.PathValue("id")
	list, err := refunds.OfOrder(r.Context(), s.Pool, id)
	if err != nil {
		return nil, err
	}
	var total int64
	for _, x := range list {
		total += x.AmountMinor
	}
	return map[string]any{"order_id": id, "refunds": list, "refunded_minor": total}, nil
}

func (s *Server) orderPayments(r *http.Request) (any, error) {
	id := r.PathValue("id")
	list, err := payments.OfOrder(r.Context(), s.Pool, id)
	if err != nil {
		return nil, err
	}
	return map[string]any{"order_id": id, "payments": list}, nil
}

type storeView struct {
	ID       string `json:"id"`
	Name     string `json:"name"`
	City     string `json:"city"`
	Country  string `json:"country"`
	Timezone string `json:"timezone"`
	Currency string `json:"currency"`
}

func (s *Server) listStores(r *http.Request) (any, error) {
	out := []storeView{}
	for _, st := range s.Dir.Stores() {
		out = append(out, storeView{st.ID, st.Name, st.City, st.Country, st.Timezone, st.Currency})
	}
	return map[string]any{"stores": out}, nil
}

func (s *Server) getStore(r *http.Request) (any, error) {
	st, ok := s.Dir.Store(r.PathValue("id"))
	if !ok {
		return nil, notFound("no store %s", r.PathValue("id"))
	}
	return map[string]any{"store": storeView{st.ID, st.Name, st.City, st.Country, st.Timezone, st.Currency}}, nil
}

func (s *Server) storeOrders(r *http.Request) (any, error) {
	id := r.PathValue("id")
	if _, ok := s.Dir.Store(id); !ok {
		return nil, notFound("no store %s", id)
	}
	to, err := timeParam(r, "to", time.Date(2100, 1, 1, 0, 0, 0, 0, time.UTC))
	if err != nil {
		return nil, err
	}
	from, err := timeParam(r, "from", to.AddDate(0, 0, -1))
	if err != nil {
		return nil, err
	}
	n, err := limit(r)
	if err != nil {
		return nil, err
	}
	rows, err := orders.ByStore(r.Context(), s.Pool, id, from, to, n)
	if err != nil {
		return nil, err
	}
	if rows == nil {
		rows = []orders.Row{}
	}
	return map[string]any{"store_id": id, "orders": rows}, nil
}

type dayView struct {
	Day        string `json:"day"`
	Orders     int    `json:"orders"`
	GrossMinor int64  `json:"gross_minor"`
	Currency   string `json:"currency"`
}

func (s *Server) storeDays(r *http.Request) (any, error) {
	id := r.PathValue("id")
	st, ok := s.Dir.Store(id)
	if !ok {
		return nil, notFound("no store %s", id)
	}
	from, err := dayParam(r, "from", "2000-01-01")
	if err != nil {
		return nil, err
	}
	to, err := dayParam(r, "to", "2100-01-01")
	if err != nil {
		return nil, err
	}
	rows, err := s.Pool.Query(r.Context(), `SELECT day, orders, gross_minor, coalesce(currency, $4)
FROM store_daily_totals WHERE store_id = $1 AND day >= $2 AND day <= $3 ORDER BY day`, id, from.Date(), to.Date(), st.Currency)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []dayView{}
	for rows.Next() {
		var d dayView
		var day time.Time
		if err := rows.Scan(&day, &d.Orders, &d.GrossMinor, &d.Currency); err != nil {
			return nil, err
		}
		d.Day = day.Format(time.DateOnly)
		out = append(out, d)
	}
	return map[string]any{"store_id": id, "days": out}, rows.Err()
}

func dayParam(r *http.Request, name, def string) (eventtime.Day, error) {
	v := r.URL.Query().Get(name)
	if v == "" {
		v = def
	}
	d, err := eventtime.ParseDay(v)
	if err != nil {
		return d, badRequest("%s must be a date (2006-01-02)", name)
	}
	return d, nil
}

func (s *Server) skuOrders(r *http.Request) (any, error) {
	n, err := limit(r)
	if err != nil {
		return nil, err
	}
	ids, err := orders.BySKU(r.Context(), s.Pool, r.PathValue("sku"), n)
	if err != nil {
		return nil, err
	}
	if ids == nil {
		ids = []string{}
	}
	return map[string]any{"sku": r.PathValue("sku"), "order_ids": ids}, nil
}

type warehouseView struct {
	ID        string `json:"id"`
	Name      string `json:"name"`
	City      string `json:"city"`
	Country   string `json:"country"`
	StockCode string `json:"stock_code"`
}

func (s *Server) listWarehouses(r *http.Request) (any, error) {
	out := []warehouseView{}
	for _, w := range s.Dir.Warehouses() {
		out = append(out, warehouseView{w.ID, w.Name, w.City, w.Country, w.StockCode})
	}
	return map[string]any{"warehouses": out}, nil
}

func (s *Server) deadLetters(r *http.Request) (any, error) {
	n, err := limit(r)
	if err != nil {
		return nil, err
	}
	q := r.URL.Query()
	list, err := audit.List(r.Context(), s.Pool, q.Get("group"), q.Get("reason"), n)
	if err != nil {
		return nil, err
	}
	return map[string]any{"dead_letters": list}, nil
}

type exportRun struct {
	RunID       int64            `json:"run_id"`
	Day         string           `json:"day"`
	RunAt       time.Time        `json:"run_at"`
	OrderCount  int              `json:"order_count"`
	RefundCount int              `json:"refund_count"`
	OrdersGross map[string]int64 `json:"orders_gross"`
	Refunds     map[string]int64 `json:"refunds_total"`
	DailyGross  map[string]int64 `json:"daily_gross"`
}

func (s *Server) financeExports(r *http.Request) (any, error) {
	from, err := dayParam(r, "from", "2000-01-01")
	if err != nil {
		return nil, err
	}
	to, err := dayParam(r, "to", "2100-01-01")
	if err != nil {
		return nil, err
	}
	rows, err := s.Pool.Query(r.Context(), `SELECT run_id, day, run_at, order_count, refund_count, orders_gross, refunds_total, daily_gross
FROM finance_export_runs WHERE day >= $1 AND day <= $2 ORDER BY day, run_at`, from.Date(), to.Date())
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []exportRun{}
	for rows.Next() {
		var e exportRun
		var day time.Time
		if err := rows.Scan(&e.RunID, &day, &e.RunAt, &e.OrderCount, &e.RefundCount, &e.OrdersGross, &e.Refunds, &e.DailyGross); err != nil {
			return nil, err
		}
		e.Day = day.Format(time.DateOnly)
		out = append(out, e)
	}
	return map[string]any{"runs": out}, rows.Err()
}
