// Package daily keeps store_daily_totals: per store and store-local day, the number of orders
// and their gross value (sy-daily, group store-daily). Finance's daily export and the dashboard's
// day view read it.
//
// The day of an order is the local date of its occurred_at in the store's zone (ADR 0004). Kiosk
// JSON messages count as orders too: a placement adds, a cancellation takes its total off the day
// it was cancelled on.
package daily

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kgo"

	"log/slog"

	"streamyard/internal/orders"
	"streamyard/pkg/codec"
	"streamyard/pkg/eventtime"
	"streamyard/pkg/stores"
)

// Sink adds each order to its store-day.
type Sink struct {
	Pool    *pgxpool.Pool
	Decoder *codec.OrderDecoder
	Dir     *stores.Directory
	Log     *slog.Logger
}

// Contribution is what one record adds to a store-day.
type Contribution struct {
	StoreID  string
	Day      eventtime.Day
	Orders   int
	Gross    int64
	Currency string
}

// ErrSkip is a record that adds nothing to the totals.
var ErrSkip = errors.New("not counted")

// ContributionOf decodes a record into what it adds to its store-day.
func ContributionOf(ctx context.Context, dec *codec.OrderDecoder, dir *stores.Directory, value []byte) (Contribution, error) {
	d, err := dec.Decode(ctx, value)
	if err != nil {
		if len(value) > 0 && value[0] != codec.Magic {
			// A kiosk JSON message the kiosk sink rejected: it is in that sink's dead letters
			// and was never an order.
			return Contribution{}, errors.Join(ErrSkip, err)
		}
		return Contribution{}, err
	}
	o := d.Order
	zone, err := dir.Zone(o.StoreID)
	if err != nil {
		return Contribution{}, errors.Join(ErrSkip, err)
	}
	c := Contribution{StoreID: o.StoreID, Day: eventtime.DayOf(o.OccurredAt, zone), Orders: 1, Gross: o.TotalMinor, Currency: o.Currency}
	if d.Cancelled {
		total, err := cancelledTotal(value)
		if err != nil {
			return Contribution{}, errors.Join(ErrSkip, err)
		}
		c.Orders, c.Gross = -1, -total
		return c, nil
	}
	row := orders.FromDecoded(d, 0, 0)
	if err := orders.Validate(row, dir); err != nil {
		return Contribution{}, errors.Join(ErrSkip, err)
	}
	return c, nil
}

// Handle adds one record to the totals.
func (s *Sink) Handle(ctx context.Context, rec *kgo.Record) error {
	c, err := ContributionOf(ctx, s.Decoder, s.Dir, rec.Value)
	if errors.Is(err, ErrSkip) {
		s.Log.Info("not counted", "topic", rec.Topic, "partition", rec.Partition, "offset", rec.Offset, "err", err)
		return nil
	}
	if err != nil {
		return err
	}
	_, err = s.Pool.Exec(ctx, `
INSERT INTO store_daily_totals (store_id, day, orders, gross_minor, currency, updated_at)
VALUES ($1, $2, $3, $4, $5, now())
ON CONFLICT (store_id, day) DO UPDATE SET
    orders = store_daily_totals.orders + EXCLUDED.orders,
    gross_minor = store_daily_totals.gross_minor + EXCLUDED.gross_minor,
    currency = EXCLUDED.currency,
    updated_at = now()`,
		c.StoreID, c.Day.Date(), c.Orders, c.Gross, c.Currency)
	return err
}
