// Package orders lands orders.v2 in the orders and order_lines tables (sy-orders, group
// orders-sink), and reads them back for the API and the finance export.
package orders

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// DB is what the store needs of a pool or a transaction.
type DB interface {
	Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error)
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
}

// Line is a row of order_lines.
type Line struct {
	LineNo         int    `json:"line_no"`
	SKU            string `json:"sku"`
	Qty            int    `json:"qty"`
	UnitPriceMinor int64  `json:"unit_price_minor"`
	LineTotalMinor int64  `json:"line_total_minor"`
}

// Row is a row of orders with its lines.
type Row struct {
	OrderID       string     `json:"order_id"`
	StoreID       string     `json:"store_id"`
	PlacedAt      time.Time  `json:"placed_at"`
	Currency      string     `json:"currency"`
	GrossMinor    int64      `json:"gross_minor"`
	Fulfilment    string     `json:"fulfilment"`
	DeliverySpeed string     `json:"delivery_speed"`
	CouponCode    *string    `json:"coupon_code"`
	CustomerID    *string    `json:"customer_id"`
	Status        string     `json:"status"`
	CancelledAt   *time.Time `json:"cancelled_at,omitempty"`
	Source        string     `json:"source"`
	DeviceType    *string    `json:"device_type"`
	DeviceID      *string    `json:"device_id"`
	Firmware      *string    `json:"firmware"`
	SrcPartition  *int32     `json:"-"`
	SrcOffset     *int64     `json:"-"`
	SchemaID      *int32     `json:"-"`
	Lines         []Line     `json:"lines"`
}

// Upsert writes an order and replaces its lines. Landing the same record twice leaves the same
// rows (the sink is idempotent, ADR 0002). A cancelled order stays cancelled.
func Upsert(ctx context.Context, db DB, r Row) error {
	_, err := db.Exec(ctx, `
INSERT INTO orders (order_id, store_id, placed_at, currency, gross_minor, fulfilment, delivery_speed,
                    coupon_code, customer_id, status, source, device_type, device_id, firmware,
                    src_partition, src_offset, schema_id, landed_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, 'placed', $10, $11, $12, $13, $14, $15, $16, now())
ON CONFLICT (order_id) DO UPDATE SET
    store_id = EXCLUDED.store_id, placed_at = EXCLUDED.placed_at, currency = EXCLUDED.currency,
    gross_minor = EXCLUDED.gross_minor, fulfilment = EXCLUDED.fulfilment,
    delivery_speed = EXCLUDED.delivery_speed, coupon_code = EXCLUDED.coupon_code,
    customer_id = EXCLUDED.customer_id, source = EXCLUDED.source, device_type = EXCLUDED.device_type,
    device_id = EXCLUDED.device_id, firmware = EXCLUDED.firmware, src_partition = EXCLUDED.src_partition,
    src_offset = EXCLUDED.src_offset, schema_id = EXCLUDED.schema_id`,
		r.OrderID, r.StoreID, r.PlacedAt, r.Currency, r.GrossMinor, r.Fulfilment, r.DeliverySpeed,
		r.CouponCode, r.CustomerID, r.Source, r.DeviceType, r.DeviceID, r.Firmware,
		r.SrcPartition, r.SrcOffset, r.SchemaID)
	if err != nil {
		return fmt.Errorf("orders: upsert %s: %w", r.OrderID, err)
	}
	if _, err := db.Exec(ctx, `DELETE FROM order_lines WHERE order_id = $1`, r.OrderID); err != nil {
		return fmt.Errorf("orders: lines of %s: %w", r.OrderID, err)
	}
	for _, l := range r.Lines {
		if _, err := db.Exec(ctx, `INSERT INTO order_lines (order_id, line_no, sku, qty, unit_price_minor, line_total_minor)
VALUES ($1, $2, $3, $4, $5, $6)`, r.OrderID, l.LineNo, l.SKU, l.Qty, l.UnitPriceMinor, l.LineTotalMinor); err != nil {
			return fmt.Errorf("orders: line %d of %s: %w", l.LineNo, r.OrderID, err)
		}
	}
	return nil
}

// Cancel marks an order cancelled. Cancelling an order that is not there yet is an error the
// runner retries: its placement may still be on the way.
func Cancel(ctx context.Context, db DB, orderID string, at time.Time) error {
	tag, err := db.Exec(ctx, `UPDATE orders SET status = 'cancelled', cancelled_at = $2 WHERE order_id = $1`, orderID, at)
	if err != nil {
		return fmt.Errorf("orders: cancel %s: %w", orderID, err)
	}
	if tag.RowsAffected() == 0 {
		return fmt.Errorf("orders: cancel %s: %w", orderID, ErrNotFound)
	}
	return nil
}

// ErrNotFound is an order that is not in the table.
var ErrNotFound = errors.New("order not found")

const selectRow = `SELECT order_id, store_id, placed_at, currency, gross_minor, fulfilment, delivery_speed,
       coupon_code, customer_id, status, cancelled_at, source, device_type, device_id, firmware,
       src_partition, src_offset, schema_id
FROM orders`

func scanRow(row pgx.Row) (Row, error) {
	var r Row
	err := row.Scan(&r.OrderID, &r.StoreID, &r.PlacedAt, &r.Currency, &r.GrossMinor, &r.Fulfilment,
		&r.DeliverySpeed, &r.CouponCode, &r.CustomerID, &r.Status, &r.CancelledAt, &r.Source,
		&r.DeviceType, &r.DeviceID, &r.Firmware, &r.SrcPartition, &r.SrcOffset, &r.SchemaID)
	return r, err
}

// Get reads an order with its lines.
func Get(ctx context.Context, db DB, orderID string) (Row, error) {
	r, err := scanRow(db.QueryRow(ctx, selectRow+` WHERE order_id = $1`, orderID))
	if errors.Is(err, pgx.ErrNoRows) {
		return r, ErrNotFound
	}
	if err != nil {
		return r, err
	}
	r.Lines, err = lines(ctx, db, orderID)
	return r, err
}

func lines(ctx context.Context, db DB, orderID string) ([]Line, error) {
	rows, err := db.Query(ctx, `SELECT line_no, sku, qty, unit_price_minor, line_total_minor
FROM order_lines WHERE order_id = $1 ORDER BY line_no`, orderID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Line{}
	for rows.Next() {
		var l Line
		if err := rows.Scan(&l.LineNo, &l.SKU, &l.Qty, &l.UnitPriceMinor, &l.LineTotalMinor); err != nil {
			return nil, err
		}
		out = append(out, l)
	}
	return out, rows.Err()
}

// ByStore lists a store's orders placed in [from, to), newest first, at most limit.
func ByStore(ctx context.Context, db DB, storeID string, from, to time.Time, limit int) ([]Row, error) {
	rows, err := db.Query(ctx, selectRow+` WHERE store_id = $1 AND placed_at >= $2 AND placed_at < $3
ORDER BY placed_at DESC LIMIT $4`, storeID, from, to, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []Row
	for rows.Next() {
		r, err := scanRow(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, r)
	}
	return out, rows.Err()
}

// BySKU lists the orders with a line of a SKU, newest first.
func BySKU(ctx context.Context, db DB, sku string, limit int) ([]string, error) {
	rows, err := db.Query(ctx, `SELECT o.order_id FROM order_lines l JOIN orders o USING (order_id)
WHERE l.sku = $1 ORDER BY o.placed_at DESC LIMIT $2`, sku, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []string
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		out = append(out, id)
	}
	return out, rows.Err()
}
