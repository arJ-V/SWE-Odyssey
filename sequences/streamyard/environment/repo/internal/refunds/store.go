// Package refunds lands refunds.v1 in the refunds table (sy-refunds, group refunds-sink) and
// reads them for the API and the finance export.
package refunds

import (
	"context"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	avrorefunds "streamyard/gen/avro/refunds"
)

// DB is a pool or a transaction.
type DB interface {
	Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error)
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
}

// Row is a row of refunds.
type Row struct {
	RefundID    string    `json:"refund_id"`
	OrderID     string    `json:"order_id"`
	AmountMinor int64     `json:"amount_minor"`
	Currency    string    `json:"currency"`
	ReasonCode  string    `json:"reason_code"`
	CreatedAt   time.Time `json:"created_at"`
	Note        *string   `json:"note"`
	InitiatedBy *string   `json:"initiated_by"`
}

// FromAvro maps a refund event.
func FromAvro(r avrorefunds.Refund) Row {
	return Row{RefundID: r.RefundID, OrderID: r.OrderID, AmountMinor: r.AmountMinor, Currency: r.Currency,
		ReasonCode: r.ReasonCode, CreatedAt: r.CreatedAt.UTC(), Note: r.Note, InitiatedBy: r.InitiatedBy}
}

// Insert writes a refund.
func Insert(ctx context.Context, db DB, r Row) error {
	_, err := db.Exec(ctx, `INSERT INTO refunds (refund_id, order_id, amount_minor, currency, reason_code, created_at, note, initiated_by)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8)`, r.RefundID, r.OrderID, r.AmountMinor, r.Currency, r.ReasonCode, r.CreatedAt, r.Note, r.InitiatedBy)
	return err
}

// OfOrder lists an order's refunds, oldest first.
func OfOrder(ctx context.Context, db DB, orderID string) ([]Row, error) {
	return list(ctx, db, `SELECT refund_id, order_id, amount_minor, currency, reason_code, created_at, note, initiated_by
FROM refunds WHERE order_id = $1 ORDER BY created_at, id`, orderID)
}

// Between lists the refunds created in [from, to).
func Between(ctx context.Context, db DB, from, to time.Time) ([]Row, error) {
	return list(ctx, db, `SELECT refund_id, order_id, amount_minor, currency, reason_code, created_at, note, initiated_by
FROM refunds WHERE created_at >= $1 AND created_at < $2 ORDER BY created_at, id`, from, to)
}

func list(ctx context.Context, db DB, sql string, args ...any) ([]Row, error) {
	rows, err := db.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Row{}
	for rows.Next() {
		var r Row
		if err := rows.Scan(&r.RefundID, &r.OrderID, &r.AmountMinor, &r.Currency, &r.ReasonCode, &r.CreatedAt, &r.Note, &r.InitiatedBy); err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, rows.Err()
}
