package kafkax

// Admin helpers every tool that looks at a consumer group needs: its committed offsets, and its
// lag counted the way the runner resumes (from the commit, or from the log start without one).
//
// Names given here are the cluster's names: callers resolve logical names through pkg/topics
// (topics.Topic, topics.Group) first, so a sandbox's namespace applies.

import (
	"context"
	"fmt"
	"sort"

	"github.com/twmb/franz-go/pkg/kadm"

	"streamyard/pkg/metrics"
)

// StartOffsets returns the log start offset of every partition of the topics.
func StartOffsets(ctx context.Context, adm *kadm.Client, topics ...string) (map[string]map[int32]int64, error) {
	listed, err := adm.ListStartOffsets(ctx, topics...)
	if err != nil {
		return nil, err
	}
	out := map[string]map[int32]int64{}
	var firstErr error
	listed.Each(func(o kadm.ListedOffset) {
		if o.Err != nil {
			if firstErr == nil {
				firstErr = fmt.Errorf("start offsets of %s/%d: %w", o.Topic, o.Partition, o.Err)
			}
			return
		}
		if out[o.Topic] == nil {
			out[o.Topic] = map[int32]int64{}
		}
		out[o.Topic][o.Partition] = o.Offset
	})
	return out, firstErr
}

// Committed returns a group's committed offsets on the topics (partitions without a commit are
// absent).
func Committed(ctx context.Context, adm *kadm.Client, group string, topics ...string) (map[string]map[int32]int64, error) {
	resps, err := adm.FetchOffsetsForTopics(ctx, group, topics...)
	if err != nil {
		return nil, err
	}
	out := map[string]map[int32]int64{}
	var firstErr error
	resps.Each(func(o kadm.OffsetResponse) {
		if o.Err != nil {
			if firstErr == nil {
				firstErr = fmt.Errorf("committed offsets of %s on %s/%d: %w", group, o.Topic, o.Partition, o.Err)
			}
			return
		}
		if o.At < 0 {
			return
		}
		if out[o.Topic] == nil {
			out[o.Topic] = map[int32]int64{}
		}
		out[o.Topic][o.Partition] = o.At
	})
	return out, firstErr
}

// PartitionLag is how far a group is behind on one partition.
type PartitionLag struct {
	Topic     string
	Partition int32
	Committed int64 // -1: the group has not committed on this partition
	Start     int64 // log start
	End       int64 // high watermark
	Lag       int64 // records between where the group would resume and the end
}

// Resume is the offset the group would read next: its commit, or the log start when it has none
// or its commit fell below the log start (retention deleted what it had not read).
func (l PartitionLag) Resume() int64 {
	if l.Committed < 0 || l.Committed < l.Start {
		return l.Start
	}
	return l.Committed
}

// Lag computes lag per partition from offsets already read. Every partition of ends is listed,
// sorted by topic and partition; a commit past the end (a topic recreated under the group) has
// lag 0.
func Lag(committed, starts, ends map[string]map[int32]int64) []PartitionLag {
	var out []PartitionLag
	for topic, parts := range ends {
		for p, end := range parts {
			l := PartitionLag{Topic: topic, Partition: p, Committed: -1, End: end, Start: starts[topic][p]}
			if c, ok := committed[topic][p]; ok {
				l.Committed = c
			}
			if lag := end - l.Resume(); lag > 0 {
				l.Lag = lag
			}
			out = append(out, l)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Topic != out[j].Topic {
			return out[i].Topic < out[j].Topic
		}
		return out[i].Partition < out[j].Partition
	})
	return out
}

// TotalLag sums the lag of every partition.
func TotalLag(lags []PartitionLag) int64 {
	var n int64
	for _, l := range lags {
		n += l.Lag
	}
	return n
}

// GroupLag reads a group's commits and the topics' offsets and returns its lag.
func GroupLag(ctx context.Context, adm *kadm.Client, group string, topics ...string) ([]PartitionLag, error) {
	ends, err := EndOffsets(ctx, adm, topics...)
	if err != nil {
		return nil, err
	}
	starts, err := StartOffsets(ctx, adm, topics...)
	if err != nil {
		return nil, err
	}
	committed, err := Committed(ctx, adm, group, topics...)
	if err != nil {
		return nil, err
	}
	return Lag(committed, starts, ends), nil
}

// PublishLag sets the consumer_lag gauge of a group (key: the group's logical name) to its total
// lag, the series deploy/alerts.yaml's ConsumerLagHigh reads.
func PublishLag(group string, lags []PartitionLag) {
	metrics.Set("consumer_lag", group, float64(TotalLag(lags)))
}
