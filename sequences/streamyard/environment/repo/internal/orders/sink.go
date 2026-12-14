package orders

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/codec"
	"streamyard/pkg/consume"
	"streamyard/pkg/dlq"
	"streamyard/pkg/pg"
	"streamyard/pkg/stores"
)

// Sink is the orders sink: one transaction per record, idempotent by order_id.
type Sink struct {
	Pool    *pgxpool.Pool
	Decoder *codec.OrderDecoder
	Dir     *stores.Directory
}

// Handle lands one record of orders.v2.
func (s *Sink) Handle(ctx context.Context, rec *kgo.Record) error {
	d, err := s.Decoder.Decode(ctx, rec.Value)
	if err != nil {
		return err
	}
	if d.Cancelled {
		return pg.InTx(ctx, s.Pool, func(tx pgx.Tx) error {
			return Cancel(ctx, tx, d.Order.OrderID, d.Order.OccurredAt)
		})
	}
	row := FromDecoded(d, rec.Partition, rec.Offset)
	if err := Validate(row, s.Dir); err != nil {
		if errors.Is(err, ErrInvalid) {
			return consume.Permanent(dlq.ReasonInvalid, err)
		}
		return err
	}
	return pg.InTx(ctx, s.Pool, func(tx pgx.Tx) error { return Upsert(ctx, tx, row) })
}
