// sy-refunds lands refunds.v1 in the refunds table (group refunds-sink; two replicas in
// deploy/services.yaml).
//
// It polls with the client's autocommit and inserts each batch in one transaction.
package main

import (
	"context"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/twmb/franz-go/pkg/kgo"

	avrorefunds "streamyard/gen/avro/refunds"
	"streamyard/internal/procs"
	"streamyard/internal/refunds"
	"streamyard/pkg/codec"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/pg"
	"streamyard/pkg/topics"
)

func main() {
	procs.Main("sy-refunds", func(ctx context.Context, app *procs.App) error {
		if err := app.OpenPool(ctx, 4); err != nil {
			return err
		}
		if err := app.OpenRegistry(); err != nil {
			return err
		}
		reader, err := codec.NewReader[avrorefunds.Refund](avrorefunds.Schema, app.Writers)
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
			fetches := cl.PollRecords(ctx, 500)
			if ctx.Err() != nil {
				return nil
			}
			fetches.EachError(func(t string, p int32, err error) {
				app.Log.Warn("fetch error", "topic", t, "partition", p, "err", err)
			})
			var batch []refunds.Row
			for _, rec := range fetches.Records() {
				r, _, err := reader.Decode(ctx, rec.Value)
				if err != nil {
					app.Log.Error("skipping undecodable refund", "partition", rec.Partition, "offset", rec.Offset, "err", err)
					continue
				}
				batch = append(batch, refunds.FromAvro(r))
			}
			if len(batch) == 0 {
				continue
			}
			for attempt := 1; ; attempt++ {
				err := pg.InTx(ctx, app.Pool, func(tx pgx.Tx) error {
					for _, r := range batch {
						if err := refunds.Insert(ctx, tx, r); err != nil {
							return err
						}
					}
					return nil
				})
				if err == nil {
					break
				}
				app.Log.Warn("inserting refunds failed; retrying", "count", len(batch), "attempt", attempt, "err", err)
				select {
				case <-time.After(time.Second):
				case <-ctx.Done():
					return nil
				}
			}
			app.Log.Info("refunds landed", "count", len(batch))
		}
	})
}
