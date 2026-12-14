package consume

import (
	"context"
	"fmt"
	"sort"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/kafkax"
	"streamyard/pkg/topics"
)

// Bootstrap builds a table from a compacted topic before the consumer goes live (ADR 0002,
// "State from compacted topics").
//
// When the group has no committed offset on the topic yet, Bootstrap captures the topic's high
// watermarks, reads partition 0 from its start to its watermark, then partition 1, and so on, in
// partition order, handing every record (tombstones included: Value is nil) to h. It then commits
// the watermarks as the group's offsets, and Run continues from there with the same handler. A
// group that has offsets skips the bootstrap. Arrival order during the bootstrap is therefore
// fixed: by partition, then by offset.
//
// A handler error during the bootstrap is retried like Run's; a permanent one is dead-lettered
// through cfg.DLQ.
func Bootstrap(ctx context.Context, cfg Config, h Handler) error {
	cfg.defaults()
	if len(cfg.Topics) != 1 {
		return fmt.Errorf("consume: Bootstrap reads exactly one topic")
	}
	topic := topics.Topic(cfg.Topics[0])
	group := topics.Group(cfg.Group)
	adm, cl, err := kafkax.NewAdmin()
	if err != nil {
		return err
	}
	defer cl.Close()
	committed, err := adm.FetchOffsets(ctx, group)
	if err != nil {
		return fmt.Errorf("bootstrap: offsets of %s: %w", group, err)
	}
	has := false
	committed.Each(func(o kadm.OffsetResponse) {
		if o.Topic == topic && o.At >= 0 {
			has = true
		}
	})
	if !has {
		if err := bootstrap(ctx, cfg, adm, topic, group, h); err != nil {
			return err
		}
	}
	return Run(ctx, cfg, h)
}

func bootstrap(ctx context.Context, cfg Config, adm *kadm.Client, topic, group string, h Handler) error {
	ends, err := kafkax.EndOffsets(ctx, adm, topic)
	if err != nil {
		return fmt.Errorf("bootstrap: %w", err)
	}
	starts, err := adm.ListStartOffsets(ctx, topic)
	if err != nil {
		return fmt.Errorf("bootstrap: %w", err)
	}
	parts := make([]int32, 0, len(ends[topic]))
	for p := range ends[topic] {
		parts = append(parts, p)
	}
	sort.Slice(parts, func(i, j int) bool { return parts[i] < parts[j] })
	t0 := time.Now()
	total := 0
	proc := &recordProcessor{h: h}
	for _, p := range parts {
		end := ends[topic][p]
		start := int64(0)
		if o, ok := starts.Lookup(topic, p); ok {
			start = o.Offset
		}
		if start >= end {
			continue
		}
		cl, err := kafkax.NewClient(append([]kgo.Opt{
			kgo.ConsumePartitions(map[string]map[int32]kgo.Offset{topic: {p: kgo.NewOffset().At(start)}}),
			kgo.FetchMaxWait(200 * time.Millisecond),
		}, cfg.ClientOpts...)...)
		if err != nil {
			return err
		}
		n, err := readTo(ctx, cfg, cl, proc, end)
		cl.Close()
		if err != nil {
			return fmt.Errorf("bootstrap %s/%d: %w", topic, p, err)
		}
		total += n
	}
	offs := kadm.Offsets{}
	for p, end := range ends[topic] {
		offs.Add(kadm.Offset{Topic: topic, Partition: p, At: end, LeaderEpoch: -1, Metadata: "bootstrap"})
	}
	resp, err := adm.CommitOffsets(ctx, group, offs)
	if err == nil {
		err = resp.Error()
	}
	if err != nil {
		return fmt.Errorf("bootstrap: committing %s: %w", group, err)
	}
	cfg.Log.Info("bootstrap done", "group", group, "topic", topic, "records", total, "seconds", time.Since(t0).Seconds())
	return nil
}

// readTo hands every record of the client's one partition to proc until offset end.
func readTo(ctx context.Context, cfg Config, cl *kgo.Client, proc *recordProcessor, end int64) (int, error) {
	n := 0
	w := &worker{r: &runner{cfg: cfg, cl: cl}}
	w.ctx = ctx
	for {
		fetches := cl.PollFetches(ctx)
		if ctx.Err() != nil {
			return n, ctx.Err()
		}
		if errs := fetches.Errors(); len(errs) > 0 {
			return n, errs[0].Err
		}
		var recs []*kgo.Record
		fetches.EachRecord(func(r *kgo.Record) {
			if r.Offset < end {
				recs = append(recs, r)
			}
		})
		for _, rec := range recs {
			attempt := 0
			for {
				if _, err := bootstrapOne(ctx, proc, w, rec); err == nil {
					break
				} else {
					attempt++
					wait := backoff(cfg.RetryMin, cfg.RetryMax, attempt)
					cfg.Log.Warn("bootstrap handler failed; retrying", "topic", rec.Topic, "partition", rec.Partition,
						"offset", rec.Offset, "attempt", attempt, "err", err)
					select {
					case <-time.After(wait):
					case <-ctx.Done():
						return n, ctx.Err()
					}
				}
			}
			n++
			if rec.Offset == end-1 {
				return n, nil
			}
		}
	}
}

func bootstrapOne(ctx context.Context, proc *recordProcessor, w *worker, rec *kgo.Record) (int, error) {
	err := proc.h(ctx, rec)
	if err == nil {
		return 1, nil
	}
	if pe, ok := AsPermanent(err); ok && w.r.cfg.DLQ != nil {
		if derr := w.r.cfg.DLQ.Send(ctx, rec, pe.Reason, pe.Err); derr != nil {
			return 0, derr
		}
		return 1, nil
	}
	return 0, err
}
