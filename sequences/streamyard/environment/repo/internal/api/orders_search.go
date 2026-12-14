package api

// Order search, for customer service and the dashboards.
//
//	GET /v1/orders?store=&customer=&sku=&status=&fulfilment=&speed=&from=&to=&limit=&cursor=
//
// The search returns order summaries (no lines), newest first, over a window of placement time:
// the last day by default, at most 31 days. A customer or SKU search may span up to 400 days, since
// those filters are selective on their own (each has its index). Filters combine with AND.

import (
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// orderSummary is an order without its lines.
type orderSummary struct {
	OrderID       string     `json:"order_id"`
	StoreID       string     `json:"store_id"`
	PlacedAt      time.Time  `json:"placed_at"`
	Currency      string     `json:"currency"`
	GrossMinor    int64      `json:"gross_minor"`
	Fulfilment    string     `json:"fulfilment"`
	DeliverySpeed string     `json:"delivery_speed"`
	Status        string     `json:"status"`
	CancelledAt   *time.Time `json:"cancelled_at,omitempty"`
	CustomerID    *string    `json:"customer_id"`
	LineCount     int        `json:"line_count"`
}

const (
	orderWindowDefault   = 24 * time.Hour
	orderWindowMax       = 31 * 24 * time.Hour
	orderWindowSelective = 400 * 24 * time.Hour
)

// token is what a channel or delivery speed looks like: upper-case words joined by underscores.
var token = regexp.MustCompile(`^[A-Z][A-Z0-9_]{0,39}$`)

// orderFilter is a parsed search.
type orderFilter struct {
	store, customer, sku, status, fulfilment, speed string
	from, to                                        time.Time
}

func (s *Server) parseOrderFilter(r *http.Request) (orderFilter, error) {
	q := r.URL.Query()
	f := orderFilter{
		store:      strings.TrimSpace(q.Get("store")),
		customer:   strings.TrimSpace(q.Get("customer")),
		sku:        strings.TrimSpace(q.Get("sku")),
		status:     strings.TrimSpace(q.Get("status")),
		fulfilment: strings.TrimSpace(q.Get("fulfilment")),
		speed:      strings.TrimSpace(q.Get("speed")),
	}
	if f.store != "" {
		if _, ok := s.Dir.Store(f.store); !ok {
			return f, notFound("no store %s", f.store)
		}
	}
	switch f.status {
	case "", "placed", "cancelled":
	default:
		return f, badRequest("status must be placed or cancelled")
	}
	if f.fulfilment != "" && !token.MatchString(f.fulfilment) {
		return f, badRequest("fulfilment must be a channel code (upper case, like HOME_DELIVERY)")
	}
	if f.speed != "" && !token.MatchString(f.speed) {
		return f, badRequest("speed must be a delivery speed (upper case, like STANDARD)")
	}
	max := orderWindowMax
	if f.customer != "" || f.sku != "" {
		max = orderWindowSelective
	}
	from, to, err := window(r, time.Now(), orderWindowDefault, max)
	if err != nil {
		return f, err
	}
	f.from, f.to = from, to
	return f, nil
}

func (s *Server) searchOrders(r *http.Request) (any, error) {
	f, err := s.parseOrderFilter(r)
	if err != nil {
		return nil, err
	}
	p, err := pageParams(r, "orders")
	if err != nil {
		return nil, err
	}
	var sb strings.Builder
	sb.WriteString(`SELECT o.order_id, o.store_id, o.placed_at, o.currency, o.gross_minor, o.fulfilment, o.delivery_speed,
       o.status, o.cancelled_at, o.customer_id,
       (SELECT count(*) FROM order_lines l WHERE l.order_id = o.order_id)
FROM orders o
WHERE o.placed_at >= $1 AND o.placed_at < $2`)
	args := []any{f.from, f.to}
	arg := func(v any) string {
		args = append(args, v)
		return "$" + strconv.Itoa(len(args))
	}
	if f.store != "" {
		sb.WriteString(" AND o.store_id = " + arg(f.store))
	}
	if f.customer != "" {
		sb.WriteString(" AND o.customer_id = " + arg(f.customer))
	}
	if f.sku != "" {
		sb.WriteString(" AND EXISTS (SELECT 1 FROM order_lines l WHERE l.order_id = o.order_id AND l.sku = " + arg(f.sku) + ")")
	}
	if f.status != "" {
		sb.WriteString(" AND o.status = " + arg(f.status))
	}
	if f.fulfilment != "" {
		sb.WriteString(" AND o.fulfilment = " + arg(f.fulfilment))
	}
	if f.speed != "" {
		sb.WriteString(" AND o.delivery_speed = " + arg(f.speed))
	}
	if p.after != nil {
		sb.WriteString(" AND (o.placed_at, o.order_id) < (" + arg(p.after.At) + ", " + arg(p.after.Key) + ")")
	}
	sb.WriteString(" ORDER BY o.placed_at DESC, o.order_id DESC LIMIT " + arg(p.fetch()))

	rows, err := s.Pool.Query(r.Context(), sb.String(), args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []orderSummary{}
	for rows.Next() {
		var o orderSummary
		if err := rows.Scan(&o.OrderID, &o.StoreID, &o.PlacedAt, &o.Currency, &o.GrossMinor, &o.Fulfilment, &o.DeliverySpeed,
			&o.Status, &o.CancelledAt, &o.CustomerID, &o.LineCount); err != nil {
			return nil, err
		}
		o.PlacedAt = o.PlacedAt.UTC()
		if o.CancelledAt != nil {
			t := o.CancelledAt.UTC()
			o.CancelledAt = &t
		}
		out = append(out, o)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	n, next := p.next(len(out), func(i int) cursor { return cursor{At: out[i].PlacedAt, Key: out[i].OrderID} })
	return pageBody("orders", out[:n], p, next, map[string]any{
		"from": f.from.Format(time.RFC3339), "to": f.to.Format(time.RFC3339),
	}), nil
}
