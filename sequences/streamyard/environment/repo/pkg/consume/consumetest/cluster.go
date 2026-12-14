package consumetest

import (
	"context"
	"fmt"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"
)

// CreateTopic creates a topic with configs (for example cleanup.policy=compact for a state
// topic). The name is used as given: in a namespace, pass topics.Topic(name).
func (c *Cluster) CreateTopic(t testing.TB, name string, partitions int32, configs map[string]string) {
	t.Helper()
	var cfg map[string]*string
	if len(configs) > 0 {
		cfg = map[string]*string{}
		for k, v := range configs {
			v := v
			cfg[k] = &v
		}
	}
	resp, err := c.Admin(t).CreateTopic(context.Background(), partitions, 1, cfg, name)
	if err == nil {
		err = resp.Err
	}
	if err != nil {
		t.Fatalf("creating %s: %v", name, err)
	}
}

// TopicConfig returns one config of a topic as the cluster reports it.
func (c *Cluster) TopicConfig(t testing.TB, topic, key string) string {
	t.Helper()
	rcs, err := c.Admin(t).DescribeTopicConfigs(context.Background(), topic)
	if err != nil {
		t.Fatal(err)
	}
	rc, err := rcs.On(topic, nil)
	if err != nil {
		t.Fatal(err)
	}
	for _, cfg := range rc.Configs {
		if cfg.Key == key && cfg.Value != nil {
			return *cfg.Value
		}
	}
	return ""
}

// HighWatermarks returns the end offset of every partition of a topic.
func (c *Cluster) HighWatermarks(t testing.TB, topic string) map[int32]int64 {
	t.Helper()
	ends, err := c.Admin(t).ListEndOffsets(context.Background(), topic)
	if err != nil {
		t.Fatal(err)
	}
	out := map[int32]int64{}
	ends.Each(func(o kadm.ListedOffset) {
		if o.Topic == topic {
			out[o.Partition] = o.Offset
		}
	})
	return out
}

// ProduceN writes n records to a partition, key and value made from the index (i from 0), and
// waits for all of them. It returns the offsets they got.
func (c *Cluster) ProduceN(t testing.TB, topic string, partition int32, n int, kv func(i int) (key, value []byte)) []int64 {
	t.Helper()
	cl := c.Client(t, kgo.RecordPartitioner(kgo.ManualPartitioner()))
	recs := make([]*kgo.Record, 0, n)
	for i := 0; i < n; i++ {
		k, v := kv(i)
		recs = append(recs, &kgo.Record{Topic: topic, Partition: partition, Key: k, Value: v})
	}
	res := cl.ProduceSync(context.Background(), recs...)
	if err := res.FirstErr(); err != nil {
		t.Fatalf("produce to %s/%d: %v", topic, partition, err)
	}
	out := make([]int64, 0, n)
	for _, r := range res {
		out = append(out, r.Record.Offset)
	}
	return out
}

// Values is a kv function for ProduceN: key "k<i>", value "<prefix><i>".
func Values(prefix string) func(i int) ([]byte, []byte) {
	return func(i int) ([]byte, []byte) {
		return []byte(fmt.Sprintf("k%d", i)), []byte(fmt.Sprintf("%s%d", prefix, i))
	}
}

// Seed commits offsets for a group that has no members, the way an ops step or a seeding tool
// does (kadm CommitOffsets, generation -1). A consumer of the group joining later starts there.
func (c *Cluster) Seed(t testing.TB, group, topic string, offsets map[int32]int64, metadata string) {
	t.Helper()
	offs := kadm.Offsets{}
	for p, at := range offsets {
		offs.Add(kadm.Offset{Topic: topic, Partition: p, At: at, LeaderEpoch: -1, Metadata: metadata})
	}
	resp, err := c.Admin(t).CommitOffsets(context.Background(), group, offs)
	if err == nil {
		err = resp.Error()
	}
	if err != nil {
		t.Fatalf("seeding %s on %s: %v", group, topic, err)
	}
}

// CommittedMetadata returns the metadata string committed with each partition's offset.
func (c *Cluster) CommittedMetadata(t testing.TB, group, topic string) map[int32]string {
	t.Helper()
	got, err := c.Admin(t).FetchOffsets(context.Background(), group)
	if err != nil {
		t.Fatal(err)
	}
	out := map[int32]string{}
	got.Each(func(o kadm.OffsetResponse) {
		if o.Topic == topic {
			out[o.Partition] = o.Metadata
		}
	})
	return out
}

// Members returns the member ids of a group as the coordinator reports them ("" while it has
// none).
func (c *Cluster) Members(t testing.TB, group string) []string {
	t.Helper()
	described, err := c.Admin(t).DescribeGroups(context.Background(), group)
	if err != nil {
		t.Fatal(err)
	}
	var out []string
	for _, g := range described {
		for _, m := range g.Members {
			out = append(out, m.MemberID)
		}
	}
	return out
}

// WaitMembers waits until a group has n members.
func (c *Cluster) WaitMembers(t testing.TB, group string, n int, timeout time.Duration) {
	t.Helper()
	deadline := time.Now().Add(timeout)
	for {
		if got := len(c.Members(t, group)); got == n {
			return
		} else if time.Now().After(deadline) {
			t.Fatalf("group %s has %d members, want %d", group, got, n)
		}
		time.Sleep(20 * time.Millisecond)
	}
}

// DeleteGroup deletes a group with no members (as group.delete does).
func (c *Cluster) DeleteGroup(t testing.TB, group string) {
	t.Helper()
	resp, err := c.Admin(t).DeleteGroup(context.Background(), group)
	if err == nil {
		err = resp.Err
	}
	if err != nil {
		t.Fatalf("deleting group %s: %v", group, err)
	}
}

// LogStart returns the log start offset of every partition of a topic (after compaction or
// DeleteRecords it can be above zero).
func (c *Cluster) LogStart(t testing.TB, topic string) map[int32]int64 {
	t.Helper()
	starts, err := c.Admin(t).ListStartOffsets(context.Background(), topic)
	if err != nil {
		t.Fatal(err)
	}
	out := map[int32]int64{}
	starts.Each(func(o kadm.ListedOffset) {
		if o.Topic == topic {
			out[o.Partition] = o.Offset
		}
	})
	return out
}

// DeleteRecordsBefore moves a partition's log start to offset, as retention would.
func (c *Cluster) DeleteRecordsBefore(t testing.TB, topic string, partition int32, offset int64) {
	t.Helper()
	offs := kadm.Offsets{}
	offs.Add(kadm.Offset{Topic: topic, Partition: partition, At: offset, LeaderEpoch: -1})
	resp, err := c.Admin(t).DeleteRecords(context.Background(), offs)
	if err == nil {
		err = resp.Error()
	}
	if err != nil {
		t.Fatalf("delete records %s/%d before %d: %v", topic, partition, offset, err)
	}
}

// State returns a group's state as the coordinator reports it (Empty, PreparingRebalance,
// CompletingRebalance, Stable, Dead).
func (c *Cluster) State(t testing.TB, group string) string {
	t.Helper()
	described, err := c.Admin(t).DescribeGroups(context.Background(), group)
	if err != nil {
		t.Fatal(err)
	}
	g, ok := described[group]
	if !ok {
		return ""
	}
	return g.State
}

// WaitState waits until a group is in one of the states.
func (c *Cluster) WaitState(t testing.TB, group string, timeout time.Duration, states ...string) string {
	t.Helper()
	deadline := time.Now().Add(timeout)
	for {
		got := c.State(t, group)
		for _, s := range states {
			if got == s {
				return got
			}
		}
		if time.Now().After(deadline) {
			t.Fatalf("group %s is %q, want one of %v", group, got, states)
		}
		time.Sleep(10 * time.Millisecond)
	}
}
