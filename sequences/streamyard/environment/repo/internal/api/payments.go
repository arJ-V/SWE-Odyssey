package api

// Payments by themselves, and a summary for the payments dashboard.
//
//	GET /v1/payments?from=&to=&status=&method=&currency=&order=&limit=&cursor=
//	GET /v1/payments/summary?from=&to=&by=status|method|scheme|three_ds
//	GET /v1/payments/{id}
//
// payments holds one row per payment id with its latest status by event time (sy-payments,
// ADR 0002); a payment's history is not kept here (the topic has it). Lists are by occurred_at,
// newest first, the last day by default and at most 31 days. The summary groups a window (the last
// day by default, at most 92 days) by one dimension and gives counts and amounts per currency.

import (
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"

	"streamyard/internal/payments"
)

const (
	paymentWindowDefault = 24 * time.Hour
	paymentWindowMax     = 31 * 24 * time.Hour
	paymentSummaryMax    = 92 * 24 * time.Hour
)

// paymentStatuses and paymentMethods are the symbols of the payments contract
// (schemas/payments.v1-value). A filter outside them is a 400, so a typo is not an empty list.
var (
	paymentStatuses = []string{"AUTHORISED", "CAPTURED", "DECLINED", "VOIDED"}
	paymentMethods  = []string{"CARD", "WALLET", "VOUCHER", "CASH", "OTHER"}
)

func oneOf(v string, set []string) bool {
	for _, s := range set {
		if v == s {
			return true
		}
	}
	return false
}

const paymentColumns = `payment_id, order_id, amount_minor, currency, method, status, occurred_at, psp_reference, card_scheme, three_ds`

func scanPayment(row interface{ Scan(...any) error }) (payments.Row, error) {
	var p payments.Row
	err := row.Scan(&p.PaymentID, &p.OrderID, &p.AmountMinor, &p.Currency, &p.Method, &p.Status, &p.OccurredAt,
		&p.PSPReference, &p.CardScheme, &p.ThreeDS)
	p.OccurredAt = p.OccurredAt.UTC()
	return p, err
}

func (s *Server) listPayments(r *http.Request) (any, error) {
	q := r.URL.Query()
	status, method := strings.TrimSpace(q.Get("status")), strings.TrimSpace(q.Get("method"))
	if status != "" && !oneOf(status, paymentStatuses) {
		return nil, badRequest("status must be one of %s", strings.Join(paymentStatuses, ", "))
	}
	if method != "" && !oneOf(method, paymentMethods) {
		return nil, badRequest("method must be one of %s", strings.Join(paymentMethods, ", "))
	}
	currency := strings.TrimSpace(q.Get("currency"))
	if currency != "" && !isCurrency(currency) {
		return nil, badRequest("currency must be an ISO 4217 code (like EUR)")
	}
	from, to, err := window(r, time.Now(), paymentWindowDefault, paymentWindowMax)
	if err != nil {
		return nil, err
	}
	p, err := pageParams(r, "payments")
	if err != nil {
		return nil, err
	}
	args := []any{from, to, status, method, currency, strings.TrimSpace(q.Get("order"))}
	sql := `SELECT ` + paymentColumns + ` FROM payments
WHERE occurred_at >= $1 AND occurred_at < $2
  AND ($3 = '' OR status = $3) AND ($4 = '' OR method = $4) AND ($5 = '' OR currency = $5) AND ($6 = '' OR order_id = $6)`
	if p.after != nil {
		args = append(args, p.after.At, p.after.Key)
		sql += ` AND (occurred_at, payment_id) < ($7, $8)`
	}
	args = append(args, p.fetch())
	sql += ` ORDER BY occurred_at DESC, payment_id DESC LIMIT $` + strconv.Itoa(len(args))
	rows, err := s.Pool.Query(r.Context(), sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []payments.Row{}
	for rows.Next() {
		pr, err := scanPayment(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, pr)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	n, next := p.next(len(out), func(i int) cursor { return cursor{At: out[i].OccurredAt, Key: out[i].PaymentID} })
	return pageBody("payments", out[:n], p, next, map[string]any{
		"from": from.Format(time.RFC3339), "to": to.Format(time.RFC3339),
	}), nil
}

func (s *Server) getPayment(r *http.Request) (any, error) {
	id := r.PathValue("id")
	pr, err := scanPayment(s.Pool.QueryRow(r.Context(), `SELECT `+paymentColumns+` FROM payments WHERE payment_id = $1`, id))
	if isNoRows(err) {
		return nil, notFound("no payment %s", id)
	}
	if err != nil {
		return nil, err
	}
	// The other payments of the same order (a retry after a decline, a split tender), by id only.
	rows, err := s.Pool.Query(r.Context(), `SELECT payment_id FROM payments WHERE order_id = $1 AND payment_id <> $2 ORDER BY occurred_at, payment_id`,
		pr.OrderID, pr.PaymentID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	others := []string{}
	for rows.Next() {
		var other string
		if err := rows.Scan(&other); err != nil {
			return nil, err
		}
		others = append(others, other)
	}
	return map[string]any{"payment": pr, "order_payment_ids": others}, rows.Err()
}

// summaryDimensions maps ?by= to the column it groups by.
var summaryDimensions = map[string]string{
	"status":   "status",
	"method":   "method",
	"scheme":   "coalesce(card_scheme, '')",
	"three_ds": "CASE WHEN three_ds THEN 'yes' ELSE 'no' END",
}

// summaryGroup is one group of a summary.
type summaryGroup struct {
	Value  string           `json:"value"`
	Count  int64            `json:"count"`
	Amount map[string]int64 `json:"amount_minor"`
}

func (s *Server) paymentsSummary(r *http.Request) (any, error) {
	by := strings.TrimSpace(r.URL.Query().Get("by"))
	if by == "" {
		by = "status"
	}
	expr, ok := summaryDimensions[by]
	if !ok {
		names := make([]string, 0, len(summaryDimensions))
		for k := range summaryDimensions {
			names = append(names, k)
		}
		sort.Strings(names)
		return nil, badRequest("by must be one of %s", strings.Join(names, ", "))
	}
	from, to, err := window(r, time.Now(), paymentWindowDefault, paymentSummaryMax)
	if err != nil {
		return nil, err
	}
	rows, err := s.Pool.Query(r.Context(), `SELECT `+expr+` AS v, currency, count(*), coalesce(sum(amount_minor), 0)
FROM payments WHERE occurred_at >= $1 AND occurred_at < $2 GROUP BY v, currency ORDER BY v, currency`, from, to)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	groups := []*summaryGroup{}
	index := map[string]*summaryGroup{}
	var total int64
	for rows.Next() {
		var v, cur string
		var n, amount int64
		if err := rows.Scan(&v, &cur, &n, &amount); err != nil {
			return nil, err
		}
		g := index[v]
		if g == nil {
			g = &summaryGroup{Value: v, Amount: map[string]int64{}}
			index[v] = g
			groups = append(groups, g)
		}
		g.Count += n
		g.Amount[cur] += amount
		total += n
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return map[string]any{
		"by": by, "from": from.Format(time.RFC3339), "to": to.Format(time.RFC3339),
		"count": total, "groups": groups,
	}, nil
}
