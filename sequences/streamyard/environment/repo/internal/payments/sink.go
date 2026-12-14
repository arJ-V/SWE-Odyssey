// Package payments lands payments.v1 in the payments table (sy-payments, group payments-sink):
// one row per payment id, the latest status by occurred_at.
package payments

import (
	"context"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kgo"

	avropayments "streamyard/gen/avro/payments"
	"streamyard/pkg/codec"
	"streamyard/pkg/consume"
	"streamyard/pkg/dlq"
)

// Row is a row of payments.
type Row struct {
	PaymentID    string    `json:"payment_id"`
	OrderID      string    `json:"order_id"`
	AmountMinor  int64     `json:"amount_minor"`
	Currency     string    `json:"currency"`
	Method       string    `json:"method"`
	Status       string    `json:"status"`
	OccurredAt   time.Time `json:"occurred_at"`
	PSPReference *string   `json:"psp_reference"`
	CardScheme   *string   `json:"card_scheme"`
	ThreeDS      bool      `json:"three_ds"`
}

// Sink is the payments sink.
type Sink struct {
	Pool       *pgxpool.Pool
	Reader     *codec.Reader[avropayments.Payment]
	Currencies map[string]bool
}

// Validate checks a payment.
func Validate(p avropayments.Payment, currencies map[string]bool) error {
	switch {
	case p.PaymentID == "" || p.OrderID == "":
		return fmt.Errorf("payment without ids")
	case p.AmountMinor <= 0:
		return fmt.Errorf("payment %s: amount %d", p.PaymentID, p.AmountMinor)
	case !currencies[p.Currency]:
		return fmt.Errorf("payment %s: unknown currency %q", p.PaymentID, p.Currency)
	}
	return nil
}

// Handle lands one payment event.
func (s *Sink) Handle(ctx context.Context, rec *kgo.Record) error {
	p, _, err := s.Reader.Decode(ctx, rec.Value)
	if err != nil {
		return err
	}
	if err := Validate(p, s.Currencies); err != nil {
		return consume.Permanent(dlq.ReasonInvalid, err)
	}
	_, err = s.Pool.Exec(ctx, `
INSERT INTO payments (payment_id, order_id, amount_minor, currency, method, status, occurred_at, psp_reference, card_scheme, three_ds)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
ON CONFLICT (payment_id) DO UPDATE SET
    status = EXCLUDED.status, occurred_at = EXCLUDED.occurred_at, psp_reference = EXCLUDED.psp_reference,
    card_scheme = EXCLUDED.card_scheme, three_ds = EXCLUDED.three_ds
WHERE payments.occurred_at <= EXCLUDED.occurred_at`,
		p.PaymentID, p.OrderID, p.AmountMinor, p.Currency, string(p.Method), string(p.Status), p.OccurredAt.UTC(),
		p.PSPReference, p.CardScheme, p.ThreeDS)
	return err
}

// Currencies reads the known currencies.
func Currencies(ctx context.Context, pool *pgxpool.Pool) (map[string]bool, error) {
	rows, err := pool.Query(ctx, `SELECT code FROM currencies`)
	if err != nil {
		return nil, err
	}
	codes, err := pgx.CollectRows(rows, pgx.RowTo[string])
	if err != nil {
		return nil, err
	}
	out := map[string]bool{}
	for _, c := range codes {
		out[c] = true
	}
	return out, nil
}

// OfOrder lists an order's payments.
func OfOrder(ctx context.Context, pool *pgxpool.Pool, orderID string) ([]Row, error) {
	rows, err := pool.Query(ctx, `SELECT payment_id, order_id, amount_minor, currency, method, status, occurred_at, psp_reference, card_scheme, three_ds
FROM payments WHERE order_id = $1 ORDER BY occurred_at`, orderID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Row{}
	for rows.Next() {
		var r Row
		if err := rows.Scan(&r.PaymentID, &r.OrderID, &r.AmountMinor, &r.Currency, &r.Method, &r.Status, &r.OccurredAt,
			&r.PSPReference, &r.CardScheme, &r.ThreeDS); err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, rows.Err()
}
