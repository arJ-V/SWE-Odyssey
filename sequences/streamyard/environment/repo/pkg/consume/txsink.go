package consume

import (
	"context"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/metrics"
	"streamyard/pkg/topics"
)

// TxHandler applies one record inside the sink's transaction. Its writes and the partition's
// next offset commit together, or not at all.
type TxHandler func(ctx context.Context, tx pgx.Tx, rec *kgo.Record) error

// RunTx runs a transactional sink (ADR 0002, "Sinks that are not idempotent"): the records of a
// batch and the next offset of their partition are written in one Postgres transaction, in
// sink_offsets (group, topic, partition). On assignment a partition starts at its row in
// sink_offsets; a partition without a row starts where the group's Kafka offsets are (or at the
// start policy, if the group has none). Kafka offsets are committed as well, after the
// transaction, so `streamctl groups lag` keeps working; they are never read back once a row
// exists.
//
// A permanent error dead-letters the record (Config.DLQ) before the batch commits; the record's
// own writes are rolled back to a savepoint. Any other error rolls the batch back and retries it.
func RunTx(ctx context.Context, cfg Config, pool *pgxpool.Pool, h TxHandler) error {
	p := &txProcessor{pool: pool, h: h, group: topics.Group(cfg.Group)}
	adjust := kgo.AdjustFetchOffsetsFn(func(ctx context.Context, offs map[string]map[int32]kgo.Offset) (map[string]map[int32]kgo.Offset, error) {
		return p.adjust(ctx, offs)
	})
	return run(ctx, cfg, p, true, []kgo.Opt{adjust})
}

type txProcessor struct {
	pool  *pgxpool.Pool
	h     TxHandler
	group string
}

// adjust replaces the offsets the group would start at with the sink's own.
func (p *txProcessor) adjust(ctx context.Context, offs map[string]map[int32]kgo.Offset) (map[string]map[int32]kgo.Offset, error) {
	for topic, parts := range offs {
		for part := range parts {
			next, ok, err := SinkOffset(ctx, p.pool, p.group, topic, part)
			if err != nil {
				return nil, fmt.Errorf("txsink: reading sink_offsets: %w", err)
			}
			if ok {
				offs[topic][part] = kgo.NewOffset().At(next)
			}
		}
	}
	return offs, nil
}

// SinkOffset reads the next offset a transactional sink will read on a partition.
func SinkOffset(ctx context.Context, pool *pgxpool.Pool, group, topic string, partition int32) (int64, bool, error) {
	var next int64
	err := pool.QueryRow(ctx, `SELECT next_offset FROM sink_offsets WHERE group_id = $1 AND topic = $2 AND partition = $3`,
		group, topic, partition).Scan(&next)
	if errors.Is(err, pgx.ErrNoRows) {
		return 0, false, nil
	}
	return next, err == nil, err
}

// SetSinkOffset writes a transactional sink's next offset inside tx.
func SetSinkOffset(ctx context.Context, tx pgx.Tx, group, topic string, partition int32, next int64) error {
	_, err := tx.Exec(ctx, `INSERT INTO sink_offsets (group_id, topic, partition, next_offset, updated_at)
VALUES ($1, $2, $3, $4, now())
ON CONFLICT (group_id, topic, partition) DO UPDATE SET next_offset = EXCLUDED.next_offset, updated_at = now()`,
		group, topic, partition, next)
	return err
}

func (p *txProcessor) process(ctx context.Context, w *worker, recs []*kgo.Record) (int, error) {
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return 0, err
	}
	defer tx.Rollback(context.Background()) //nolint:errcheck // after Commit this is a no-op
	var dead int
	for _, rec := range recs {
		if _, err := tx.Exec(ctx, "SAVEPOINT rec"); err != nil {
			return 0, err
		}
		herr := p.h(ctx, tx, rec)
		if herr == nil {
			if _, err := tx.Exec(ctx, "RELEASE SAVEPOINT rec"); err != nil {
				return 0, err
			}
			continue
		}
		pe, ok := AsPermanent(herr)
		if !ok || w.r.cfg.DLQ == nil {
			metrics.Inc("consume_errors_total", topics.Strip(rec.Topic))
			return 0, fmt.Errorf("%s/%d@%d: %w", rec.Topic, rec.Partition, rec.Offset, herr)
		}
		if _, err := tx.Exec(ctx, "ROLLBACK TO SAVEPOINT rec"); err != nil {
			return 0, err
		}
		if err := w.r.cfg.DLQ.Send(ctx, rec, pe.Reason, pe.Err); err != nil {
			return 0, err
		}
		dead++
		metrics.Inc("consume_dead_letters_total", topics.Strip(rec.Topic)+" "+pe.Reason)
	}
	last := recs[len(recs)-1]
	if err := SetSinkOffset(ctx, tx, p.group, last.Topic, last.Partition, last.Offset+1); err != nil {
		return 0, err
	}
	if err := tx.Commit(ctx); err != nil {
		return 0, err
	}
	w.r.cl.MarkCommitRecords(recs...)
	metrics.Add("consume_records_total", topics.Strip(last.Topic), float64(len(recs)))
	if dead > 0 {
		w.r.cfg.Log.Info("dead-lettered in batch", "group", p.group, "topic", last.Topic, "partition", last.Partition, "letters", dead)
	}
	return len(recs), nil
}
