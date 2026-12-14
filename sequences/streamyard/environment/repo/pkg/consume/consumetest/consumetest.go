// Package consumetest runs consumers against franz-go's in-memory cluster (kfake), so a runner's
// commit, revoke and retry behaviour can be tested in milliseconds and without a broker.
//
//	c := consumetest.New(t, map[string]int32{"orders.v2": 3})
//	c.Produce(t, "orders.v2", 0, []byte("214"), value)
//	stop := c.Start(t, consume.Config{Group: "orders-sink", Topics: []string{"orders.v2"}}, handler)
//	c.WaitCommitted(t, "orders-sink", "orders.v2", map[int32]int64{0: 1}, 5*time.Second)
//	stop()
//
// Rebalance starts a second member of the group while the first is inside a handler, which is
// how a deploy with two replicas behaves.
package consumetest

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kfake"
	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume"
)

// Cluster is an in-memory cluster with the environment pointed at it.
type Cluster struct {
	*kfake.Cluster
	Brokers []string
}

// New starts a cluster with the topics (name -> partitions) and points KAFKA_BROKERS at it for
// the rest of the test.
func New(t testing.TB, topics map[string]int32) *Cluster {
	t.Helper()
	c, err := kfake.NewCluster(kfake.NumBrokers(1))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(c.Close)
	out := &Cluster{Cluster: c, Brokers: c.ListenAddrs()}
	t.Setenv("KAFKA_BROKERS", out.Brokers[0])
	t.Setenv("KAFKA_USER", "")
	t.Setenv("SY_CREDENTIALS", "")
	t.Setenv("SY_NAMESPACE", "")
	adm := out.Admin(t)
	for name, parts := range topics {
		resp, err := adm.CreateTopic(context.Background(), parts, 1, nil, name)
		if err == nil {
			err = resp.Err
		}
		if err != nil {
			t.Fatalf("creating %s: %v", name, err)
		}
	}
	return out
}

// Client returns a plain client of the cluster.
func (c *Cluster) Client(t testing.TB, opts ...kgo.Opt) *kgo.Client {
	t.Helper()
	cl, err := kgo.NewClient(append([]kgo.Opt{kgo.SeedBrokers(c.Brokers...)}, opts...)...)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(cl.Close)
	return cl
}

// Admin returns an admin client of the cluster.
func (c *Cluster) Admin(t testing.TB) *kadm.Client {
	return kadm.NewClient(c.Client(t))
}

// Produce writes one record to a partition and waits for it.
func (c *Cluster) Produce(t testing.TB, topic string, partition int32, key, value []byte, headers ...kgo.RecordHeader) {
	t.Helper()
	cl := c.Client(t, kgo.RecordPartitioner(kgo.ManualPartitioner()))
	rec := &kgo.Record{Topic: topic, Partition: partition, Key: key, Value: value, Headers: headers}
	if err := cl.ProduceSync(context.Background(), rec).FirstErr(); err != nil {
		t.Fatalf("produce to %s/%d: %v", topic, partition, err)
	}
}

// Records reads every record of a topic's partition from the start.
func (c *Cluster) Records(t testing.TB, topic string, partition int32) []*kgo.Record {
	t.Helper()
	ends, err := c.Admin(t).ListEndOffsets(context.Background(), topic)
	if err != nil {
		t.Fatal(err)
	}
	end, _ := ends.Lookup(topic, partition)
	if end.Offset == 0 {
		return nil
	}
	cl := c.Client(t, kgo.ConsumePartitions(map[string]map[int32]kgo.Offset{topic: {partition: kgo.NewOffset().AtStart()}}))
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	var out []*kgo.Record
	for int64(len(out)) < end.Offset {
		fs := cl.PollFetches(ctx)
		if ctx.Err() != nil {
			t.Fatalf("reading %s/%d: got %d of %d records", topic, partition, len(out), end.Offset)
		}
		fs.EachRecord(func(r *kgo.Record) { out = append(out, r) })
	}
	return out
}

// Committed returns a group's committed offsets on a topic.
func (c *Cluster) Committed(t testing.TB, group, topic string) map[int32]int64 {
	t.Helper()
	got, err := c.Admin(t).FetchOffsets(context.Background(), group)
	if err != nil {
		t.Fatal(err)
	}
	out := map[int32]int64{}
	got.Each(func(o kadm.OffsetResponse) {
		if o.Topic == topic {
			out[o.Partition] = o.At
		}
	})
	return out
}

// WaitCommitted waits until a group's committed offsets reach want on every listed partition.
func (c *Cluster) WaitCommitted(t testing.TB, group, topic string, want map[int32]int64, timeout time.Duration) {
	t.Helper()
	deadline := time.Now().Add(timeout)
	for {
		got := c.Committed(t, group, topic)
		ok := true
		for p, w := range want {
			if got[p] < w {
				ok = false
			}
		}
		if ok {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("group %s on %s: committed %v, want at least %v", group, topic, got, want)
		}
		time.Sleep(20 * time.Millisecond)
	}
}

// Start runs consume.Run in the background; the returned function stops it and waits.
func (c *Cluster) Start(t testing.TB, cfg consume.Config, h consume.Handler) func() {
	t.Helper()
	return c.start(t, func(ctx context.Context) error { return consume.Run(ctx, c.fast(cfg), h) })
}

// StartFunc runs any consumer loop (RunTx, Bootstrap) in the background.
func (c *Cluster) StartFunc(t testing.TB, run func(ctx context.Context) error) func() {
	t.Helper()
	return c.start(t, run)
}

// Fast returns cfg with test timings (short retries and commit interval).
func (c *Cluster) Fast(cfg consume.Config) consume.Config { return c.fast(cfg) }

func (c *Cluster) fast(cfg consume.Config) consume.Config {
	if cfg.CommitInterval == 0 {
		cfg.CommitInterval = 50 * time.Millisecond
	}
	if cfg.RetryMin == 0 {
		cfg.RetryMin = 5 * time.Millisecond
	}
	if cfg.RetryMax == 0 {
		cfg.RetryMax = 50 * time.Millisecond
	}
	if cfg.RevokeGrace == 0 {
		cfg.RevokeGrace = 2 * time.Second
	}
	return cfg
}

func (c *Cluster) start(t testing.TB, run func(ctx context.Context) error) func() {
	ctx, cancel := context.WithCancel(context.Background())
	var wg sync.WaitGroup
	var runErr error
	wg.Add(1)
	go func() {
		defer wg.Done()
		runErr = run(ctx)
	}()
	var once sync.Once
	stop := func() {
		once.Do(func() {
			cancel()
			wg.Wait()
			if runErr != nil && !errors.Is(runErr, context.Canceled) {
				t.Errorf("consumer returned: %v", runErr)
			}
		})
	}
	t.Cleanup(stop)
	return stop
}

// Gate blocks handlers until opened: Enter is called from a handler, Wait waits until n handlers
// are inside, Open lets them all through.
type Gate struct {
	mu      sync.Mutex
	inside  int
	open    chan struct{}
	entered chan struct{}
}

// NewGate returns a closed gate.
func NewGate() *Gate {
	return &Gate{open: make(chan struct{}), entered: make(chan struct{}, 1024)}
}

// Enter blocks until the gate opens or ctx is done.
func (g *Gate) Enter(ctx context.Context) error {
	g.mu.Lock()
	g.inside++
	g.mu.Unlock()
	g.entered <- struct{}{}
	select {
	case <-g.open:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}

// Wait waits until n handlers have entered.
func (g *Gate) Wait(t testing.TB, n int, timeout time.Duration) {
	t.Helper()
	deadline := time.After(timeout)
	for i := 0; i < n; i++ {
		select {
		case <-g.entered:
		case <-deadline:
			t.Fatalf("only %d of %d handlers entered the gate", i, n)
		}
	}
}

// Open lets every handler through, now and later.
func (g *Gate) Open() { close(g.open) }
