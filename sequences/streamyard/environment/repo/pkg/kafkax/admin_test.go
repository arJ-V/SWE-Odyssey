package kafkax_test

import (
	"context"
	"testing"

	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/metrics"
)

// A group's commits and lag, from offsets and against an in-memory cluster (consumetest).

func TestLagCountsFromTheCommitOrTheLogStart(t *testing.T) {
	ends := map[string]map[int32]int64{"orders.v2": {0: 100, 1: 50, 2: 10, 3: 7}}
	starts := map[string]map[int32]int64{"orders.v2": {0: 0, 1: 20, 2: 0, 3: 0}}
	committed := map[string]map[int32]int64{"orders.v2": {0: 90, 1: 5, 3: 9}}
	lags := kafkax.Lag(committed, starts, ends)
	want := []struct {
		p              int32
		committed, lag int64
	}{
		{0, 90, 10}, // behind its commit
		{1, 5, 30},  // its commit fell below the log start: resumes at 20
		{2, -1, 10}, // never committed: from the log start
		{3, 9, 0},   // commit past the end (topic recreated): no lag, not negative
	}
	if len(lags) != len(want) {
		t.Fatalf("lags %+v", lags)
	}
	for i, w := range want {
		if l := lags[i]; l.Partition != w.p || l.Committed != w.committed || l.Lag != w.lag {
			t.Errorf("partition %d: %+v, want committed %d lag %d", w.p, l, w.committed, w.lag)
		}
	}
	if n := kafkax.TotalLag(lags); n != 50 {
		t.Errorf("total %d, want 50", n)
	}
}

func TestGroupLagAndPublishLagOnACluster(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"refunds.v1": 3})
	for p := int32(0); p < 3; p++ {
		c.ProduceN(t, "refunds.v1", p, 10, consumetest.Values("r-"))
	}
	c.Seed(t, "refunds-sink", "refunds.v1", map[int32]int64{0: 10, 1: 4}, "")
	adm := c.Admin(t)
	lags, err := kafkax.GroupLag(context.Background(), adm, "refunds-sink", "refunds.v1")
	if err != nil {
		t.Fatal(err)
	}
	if len(lags) != 3 || lags[0].Lag != 0 || lags[1].Lag != 6 || lags[2].Lag != 10 || lags[2].Committed != -1 {
		t.Fatalf("lags %+v", lags)
	}
	kafkax.PublishLag("refunds-sink", lags)
	if v := metrics.Snapshot()["consumer_lag"]["refunds-sink"]; v != 16 {
		t.Errorf("consumer_lag{refunds-sink} = %v, want 16", v)
	}
	committed, err := kafkax.Committed(context.Background(), adm, "nobody", "refunds.v1")
	if err != nil || len(committed) != 0 {
		t.Errorf("a group without commits: %v, %v", committed, err)
	}
}
