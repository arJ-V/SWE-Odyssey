package ops

import (
	"context"
	"fmt"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/internal/audit"
	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/topics"
)

func init() {
	Register("reindex-dead-letters", "index every letter of the registered dead-letter topics again (dead_letters)", reindexDeadLetters)
}

// reindexDeadLetters reads every registered dead-letter topic from its start to its current end
// and indexes each letter, as sy-audit does. Rows already indexed are left as they are.
func reindexDeadLetters(ctx context.Context, env *Env, _ []string) error {
	reg, err := dlq.LoadRegistry(env.Root)
	if err != nil {
		return err
	}
	ix := &audit.Indexer{Pool: env.Pool}
	for _, name := range reg.TopicNames() {
		topic := topics.Topic(name)
		ends, err := kafkax.EndOffsets(ctx, env.Admin, topic)
		if err != nil {
			return err
		}
		n := 0
		for p, end := range ends[topic] {
			if end == 0 {
				continue
			}
			cl, err := kafkax.NewClient(kgo.ConsumePartitions(map[string]map[int32]kgo.Offset{topic: {p: kgo.NewOffset().AtStart()}}))
			if err != nil {
				return err
			}
			pctx, cancel := context.WithTimeout(ctx, 2*time.Minute)
			done := false
			for !done {
				fs := cl.PollFetches(pctx)
				if pctx.Err() != nil {
					cancel()
					cl.Close()
					return fmt.Errorf("reading %s/%d: %w", topic, p, pctx.Err())
				}
				for _, rec := range fs.Records() {
					if rec.Offset >= end {
						done = true
						break
					}
					if err := ix.Handle(ctx, rec); err != nil {
						cancel()
						cl.Close()
						return err
					}
					n++
					if rec.Offset == end-1 {
						done = true
					}
				}
			}
			cancel()
			cl.Close()
		}
		fmt.Fprintf(env.Out, "reindex-dead-letters: %s: %d letters\n", topic, n)
	}
	return nil
}
