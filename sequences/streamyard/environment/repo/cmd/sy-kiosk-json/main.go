// sy-kiosk-json lands the kiosks' JSON orders from orders.json (group orders-json-sink).
//
// It predates the consumer runner: it polls with the client's autocommit (every five seconds)
// and lands each message in its own transaction. A message that cannot be parsed or landed as it
// is goes to the group's dead letters.
package main

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/internal/kiosk"
	"streamyard/internal/orders"
	"streamyard/internal/procs"
	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/pg"
	"streamyard/pkg/topics"
)

func main() {
	procs.Main("sy-kiosk-json", func(ctx context.Context, app *procs.App) error {
		if err := app.OpenPool(ctx, 4); err != nil {
			return err
		}
		if err := app.LoadDirectory(ctx); err != nil {
			return err
		}
		letters, err := app.DeadLetters()
		if err != nil {
			return err
		}
		var names []string
		for _, t := range app.Topics() {
			names = append(names, topics.Topic(t))
		}
		cl, err := kafkax.NewClient(
			kgo.ConsumerGroup(topics.Group(app.Group())),
			kgo.ConsumeTopics(names...),
			kgo.ConsumeResetOffset(kgo.NewOffset().AtStart()),
			kgo.AutoCommitInterval(5*time.Second),
		)
		if err != nil {
			return err
		}
		defer cl.Close()
		for {
			fetches := cl.PollFetches(ctx)
			if ctx.Err() != nil {
				return nil
			}
			fetches.EachError(func(t string, p int32, err error) {
				app.Log.Warn("fetch error", "topic", t, "partition", p, "err", err)
			})
			var failed error
			fetches.EachRecord(func(rec *kgo.Record) {
				if failed != nil {
					return
				}
				failed = handle(ctx, app, letters, rec)
			})
			if failed != nil {
				return failed
			}
		}
	})
}

func handle(ctx context.Context, app *procs.App, letters *dlq.Writer, rec *kgo.Record) error {
	m, err := kiosk.Parse(rec.Value)
	if err != nil {
		app.Log.Warn("unreadable kiosk message", "offset", rec.Offset, "partition", rec.Partition, "err", err)
		return letters.Send(ctx, rec, dlq.ReasonInvalid, err)
	}
	zone, err := app.Dir.Zone(m.Store)
	if err != nil {
		return letters.Send(ctx, rec, dlq.ReasonInvalid, err)
	}
	for attempt := 1; ; attempt++ {
		err = pg.InTx(ctx, app.Pool, func(tx pgx.Tx) error { return orders.LandKiosk(ctx, tx, m, zone) })
		if err == nil {
			return nil
		}
		if errors.Is(err, kiosk.ErrInvalid) {
			return letters.Send(ctx, rec, dlq.ReasonInvalid, err)
		}
		if attempt == 5 {
			return err
		}
		app.Log.Warn("landing failed; retrying", "order", m.OrderID, "attempt", attempt, "err", err)
		select {
		case <-time.After(time.Duration(attempt) * time.Second):
		case <-ctx.Done():
			return nil
		}
	}
}
