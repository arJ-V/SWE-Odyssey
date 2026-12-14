package verifysink

import (
	"context"
	"errors"
	"fmt"

	"github.com/twmb/franz-go/pkg/kgo"

	avropayments "streamyard/gen/avro/payments"
	avrorefunds "streamyard/gen/avro/refunds"
	"streamyard/internal/orders"
	"streamyard/pkg/codec"
)

func init() {
	RegisterProjector("orders", func() Projector { return &ordersProjector{} })
	RegisterProjector("refunds", func() Projector { return &refundsProjector{} })
	RegisterProjector("payments", func() Projector { return &paymentsProjector{} })
}

type ordersProjector struct{ dec *codec.OrderDecoder }

func (p *ordersProjector) Apply(ctx context.Context, env *Env, rec *kgo.Record, exp map[string]Row) error {
	if p.dec == nil {
		d, err := codec.NewOrderDecoder(env.Writers, env.Dir.Zone)
		if err != nil {
			return err
		}
		p.dec = d
	}
	d, err := p.dec.Decode(ctx, rec.Value)
	if err != nil {
		return nil // a record the sink cannot read lands nothing
	}
	if d.Cancelled {
		if row, ok := exp[d.Order.OrderID]; ok && row != nil {
			row["status"] = "cancelled"
		}
		return nil
	}
	row := orders.FromDecoded(d, rec.Partition, rec.Offset)
	if err := orders.Validate(row, env.Dir); errors.Is(err, orders.ErrInvalid) {
		return nil
	}
	exp[row.OrderID] = Row{
		"store_id": row.StoreID, "placed_at": Text(row.PlacedAt), "currency": row.Currency,
		"gross_minor": fmt.Sprint(row.GrossMinor), "fulfilment": row.Fulfilment, "status": "placed",
	}
	return nil
}

type refundsProjector struct {
	r *codec.Reader[avrorefunds.Refund]
}

func (p *refundsProjector) Apply(ctx context.Context, env *Env, rec *kgo.Record, exp map[string]Row) error {
	if p.r == nil {
		r, err := codec.NewReader[avrorefunds.Refund](avrorefunds.Schema, env.Writers)
		if err != nil {
			return err
		}
		p.r = r
	}
	r, _, err := p.r.Decode(ctx, rec.Value)
	if err != nil {
		return nil
	}
	exp[r.RefundID] = Row{"order_id": r.OrderID, "amount_minor": fmt.Sprint(r.AmountMinor), "copies": "1"}
	return nil
}

type paymentsProjector struct {
	r    *codec.Reader[avropayments.Payment]
	last map[string]int64
}

func (p *paymentsProjector) Apply(ctx context.Context, env *Env, rec *kgo.Record, exp map[string]Row) error {
	if p.r == nil {
		r, err := codec.NewReader[avropayments.Payment](avropayments.Schema, env.Writers)
		if err != nil {
			return err
		}
		p.r, p.last = r, map[string]int64{}
	}
	v, _, err := p.r.Decode(ctx, rec.Value)
	if err != nil || v.AmountMinor <= 0 {
		return nil
	}
	at := v.OccurredAt.UnixMilli()
	if prev, ok := p.last[v.PaymentID]; ok && prev > at {
		return nil
	}
	p.last[v.PaymentID] = at
	exp[v.PaymentID] = Row{"order_id": v.OrderID, "amount_minor": fmt.Sprint(v.AmountMinor), "status": string(v.Status)}
	return nil
}
