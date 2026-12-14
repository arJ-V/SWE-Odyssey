package api

// Refunds by themselves, not only under their order.
//
//	GET /v1/refunds?from=&to=&order=&reason=&currency=&limit=&cursor=
//	GET /v1/refunds/{id}
//
// The list is by created_at (the time payments created the refund, which is the time finance's
// export books it by: a UTC day, ADR 0011), newest first, over the last 7 days by default and at
// most 92 days. The single refund carries its reason's description and its order's summary.

import (
	"net/http"
	"strconv"
	"strings"
	"time"
)

// refundView is a refund row with its reason's description.
type refundView struct {
	RefundID          string    `json:"refund_id"`
	OrderID           string    `json:"order_id"`
	AmountMinor       int64     `json:"amount_minor"`
	Currency          string    `json:"currency"`
	ReasonCode        string    `json:"reason_code"`
	ReasonDescription string    `json:"reason_description"`
	CreatedAt         time.Time `json:"created_at"`
	Note              *string   `json:"note"`
	InitiatedBy       *string   `json:"initiated_by"`
	seq               int64
}

const (
	refundWindowDefault = 7 * 24 * time.Hour
	refundWindowMax     = 92 * 24 * time.Hour
)

const refundColumns = `f.id, f.refund_id, f.order_id, f.amount_minor, f.currency, f.reason_code, coalesce(c.description, ''),
       f.created_at, f.note, f.initiated_by
FROM refunds f LEFT JOIN reason_codes c ON c.code = f.reason_code`

func scanRefund(row interface{ Scan(...any) error }) (refundView, error) {
	var v refundView
	err := row.Scan(&v.seq, &v.RefundID, &v.OrderID, &v.AmountMinor, &v.Currency, &v.ReasonCode, &v.ReasonDescription,
		&v.CreatedAt, &v.Note, &v.InitiatedBy)
	v.CreatedAt = v.CreatedAt.UTC()
	return v, err
}

func (s *Server) listRefunds(r *http.Request) (any, error) {
	q := r.URL.Query()
	from, to, err := window(r, time.Now(), refundWindowDefault, refundWindowMax)
	if err != nil {
		return nil, err
	}
	p, err := pageParams(r, "refunds")
	if err != nil {
		return nil, err
	}
	reason := strings.TrimSpace(q.Get("reason"))
	if reason != "" && !token.MatchString(reason) {
		return nil, badRequest("reason must be a reason code (upper case, like DAMAGED)")
	}
	currency := strings.TrimSpace(q.Get("currency"))
	if currency != "" && !isCurrency(currency) {
		return nil, badRequest("currency must be an ISO 4217 code (like EUR)")
	}
	args := []any{from, to, strings.TrimSpace(q.Get("order")), reason, currency}
	sql := `SELECT ` + refundColumns + `
WHERE f.created_at >= $1 AND f.created_at < $2
  AND ($3 = '' OR f.order_id = $3) AND ($4 = '' OR f.reason_code = $4) AND ($5 = '' OR f.currency = $5)`
	if p.after != nil {
		args = append(args, p.after.At, p.after.Seq)
		sql += ` AND (f.created_at, f.id) < ($6, $7)`
	}
	args = append(args, p.fetch())
	sql += ` ORDER BY f.created_at DESC, f.id DESC LIMIT $` + strconv.Itoa(len(args))
	rows, err := s.Pool.Query(r.Context(), sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []refundView{}
	for rows.Next() {
		v, err := scanRefund(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, v)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	n, next := p.next(len(out), func(i int) cursor { return cursor{At: out[i].CreatedAt, Seq: out[i].seq} })
	return pageBody("refunds", out[:n], p, next, map[string]any{
		"from": from.Format(time.RFC3339), "to": to.Format(time.RFC3339),
	}), nil
}

func (s *Server) getRefund(r *http.Request) (any, error) {
	id := r.PathValue("id")
	v, err := scanRefund(s.Pool.QueryRow(r.Context(), `SELECT `+refundColumns+` WHERE f.refund_id = $1 ORDER BY f.id LIMIT 1`, id))
	if isNoRows(err) {
		return nil, notFound("no refund %s", id)
	}
	if err != nil {
		return nil, err
	}
	body := map[string]any{"refund": v, "order": nil}
	var o orderSummary
	err = s.Pool.QueryRow(r.Context(), `SELECT o.order_id, o.store_id, o.placed_at, o.currency, o.gross_minor, o.fulfilment,
       o.delivery_speed, o.status, o.cancelled_at, o.customer_id,
       (SELECT count(*) FROM order_lines l WHERE l.order_id = o.order_id)
FROM orders o WHERE o.order_id = $1`, v.OrderID).Scan(&o.OrderID, &o.StoreID, &o.PlacedAt, &o.Currency, &o.GrossMinor,
		&o.Fulfilment, &o.DeliverySpeed, &o.Status, &o.CancelledAt, &o.CustomerID, &o.LineCount)
	switch {
	case isNoRows(err):
		// A refund can land before its order (the topics are independent); the order is null.
	case err != nil:
		return nil, err
	default:
		o.PlacedAt = o.PlacedAt.UTC()
		body["order"] = o
	}
	return body, nil
}

// isCurrency reports whether s looks like an ISO 4217 code. Whether we know the currency is the
// currencies table's business; a well-formed code we do not know simply matches nothing.
func isCurrency(s string) bool {
	if len(s) != 3 {
		return false
	}
	for i := 0; i < 3; i++ {
		if s[i] < 'A' || s[i] > 'Z' {
			return false
		}
	}
	return true
}
