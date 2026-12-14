// Package consume is the consumer runner every streamyard consumer is built on (ADR 0002, gate
// rule H2-commit-path).
//
// The contract:
//
//   - A record's offset is committed only after its handler returned without error (commit after
//     write). Marked offsets are committed every second and when partitions are revoked, so a
//     rebalance hands a partition over at the last record its old owner finished.
//   - Each assigned partition has a worker of its own. A partition whose handler keeps failing
//     holds only that partition; the others go on.
//   - A handler error is transient and retried with backoff, unless it is wrapped with
//     Permanent(reason, err). A permanent error is dead-lettered through the consumer's
//     dlq.Writer (Config.DLQ) and the offset moves on once the letter is acknowledged. A consumer
//     with no dead-letter writer never drops a record: the partition waits.
//   - Sinks must be idempotent: after a crash or a rebalance the records since the last commit are
//     delivered again. A sink whose write is not idempotent (running totals, state machines) uses
//     RunTx, which keeps its offsets in Postgres in the sink's own transaction.
//
// Group assignment is eager (range): on a rebalance every partition is revoked, its worker
// finishes the record it is on, and the marked offsets are committed before the group re-joins.
package consume

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"os"
	"sync"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/dlq"
	"streamyard/pkg/kafkax"
	"streamyard/pkg/metrics"
	"streamyard/pkg/topics"
)

// Handler handles one record. It returns nil once the record's effect is durable.
type Handler func(ctx context.Context, rec *kgo.Record) error

// Start is where a group with no committed offset on a partition starts.
type Start int

const (
	// Earliest starts at the beginning of the partition (the default).
	Earliest Start = iota
	// Latest starts at the end.
	Latest
)

// Config configures a consumer.
type Config struct {
	Service string   // the service (deploy/services.yaml name), for logs and letters
	Group   string   // consumer group, without namespace
	Topics  []string // topics, without namespace
	Start   Start
	DLQ     *dlq.Writer // nil: permanent errors hold the partition
	Log     *slog.Logger

	// Tuning; zero values take the defaults.
	MaxPollRecords int
	QueueHigh      int           // pause fetching a partition whose queue is longer
	CommitInterval time.Duration // marked offsets committed this often
	RetryMin       time.Duration
	RetryMax       time.Duration
	RevokeGrace    time.Duration // how long a revoked worker may finish its record

	// Client options added to the runner's (tests use kgo options of kfake).
	ClientOpts []kgo.Opt
}

func (c *Config) defaults() {
	if c.Log == nil {
		c.Log = slog.New(slog.NewJSONHandler(os.Stderr, nil))
	}
	if c.MaxPollRecords == 0 {
		c.MaxPollRecords = 2000
	}
	if c.QueueHigh == 0 {
		c.QueueHigh = 5000
	}
	if c.CommitInterval == 0 {
		c.CommitInterval = time.Second
	}
	if c.RetryMin == 0 {
		c.RetryMin = 200 * time.Millisecond
	}
	if c.RetryMax == 0 {
		c.RetryMax = 30 * time.Second
	}
	if c.RevokeGrace == 0 {
		c.RevokeGrace = 10 * time.Second
	}
}

// PermanentError is a failure that will happen every time for this record.
type PermanentError struct {
	Reason string // a dlq reason: invalid, undecodable or late
	Err    error
}

func (e *PermanentError) Error() string { return e.Reason + ": " + e.Err.Error() }
func (e *PermanentError) Unwrap() error { return e.Err }

// Permanent wraps err as a permanent failure with a dead-letter reason.
func Permanent(reason string, err error) error {
	if err == nil {
		err = errors.New(reason)
	}
	return &PermanentError{Reason: reason, Err: err}
}

// AsPermanent returns the permanent error in err's chain, if any.
func AsPermanent(err error) (*PermanentError, bool) {
	var pe *PermanentError
	ok := errors.As(err, &pe)
	return pe, ok
}

type tp struct {
	topic     string
	partition int32
}

func (t tp) String() string { return fmt.Sprintf("%s/%d", t.topic, t.partition) }

// processor runs a worker's queue: one record at a time (Run) or in batches (RunTx).
type processor interface {
	process(ctx context.Context, w *worker, recs []*kgo.Record) (done int, err error)
}

type runner struct {
	cfg   Config
	cl    *kgo.Client
	proc  processor
	batch bool

	mu      sync.Mutex
	workers map[tp]*worker
	wg      sync.WaitGroup
}

type worker struct {
	r      *runner
	tp     tp
	mu     sync.Mutex
	cond   *sync.Cond
	queue  []*kgo.Record
	stop   bool
	paused bool
	ctx    context.Context
	cancel context.CancelFunc
	done   chan struct{}
}

// Run consumes the configured topics in the configured group until ctx is done.
func Run(ctx context.Context, cfg Config, h Handler) error {
	return run(ctx, cfg, &recordProcessor{h: h}, false, nil)
}

func run(ctx context.Context, cfg Config, proc processor, batch bool, extra []kgo.Opt) error {
	cfg.defaults()
	if cfg.Group == "" || len(cfg.Topics) == 0 {
		return errors.New("consume: a group and at least one topic are required")
	}
	r := &runner{cfg: cfg, proc: proc, batch: batch, workers: map[tp]*worker{}}
	names := make([]string, 0, len(cfg.Topics))
	for _, t := range cfg.Topics {
		names = append(names, topics.Topic(t))
	}
	reset := kgo.NewOffset().AtStart()
	if cfg.Start == Latest {
		reset = kgo.NewOffset().AtEnd()
	}
	opts := []kgo.Opt{
		kgo.ConsumerGroup(topics.Group(cfg.Group)),
		kgo.ConsumeTopics(names...),
		kgo.ConsumeResetOffset(reset),
		kgo.Balancers(kgo.RangeBalancer()),
		kgo.AutoCommitMarks(),
		kgo.AutoCommitInterval(cfg.CommitInterval),
		kgo.OnPartitionsAssigned(r.assigned),
		kgo.OnPartitionsRevoked(r.revoked),
		kgo.OnPartitionsLost(r.lost),
		kgo.FetchMaxWait(500 * time.Millisecond),
		kgo.SessionTimeout(20 * time.Second),
		kgo.RebalanceTimeout(60 * time.Second),
	}
	opts = append(opts, extra...)
	opts = append(opts, cfg.ClientOpts...)
	cl, err := kafkax.NewClient(opts...)
	if err != nil {
		return err
	}
	r.cl = cl
	cfg.Log.Info("consumer starting", "service", cfg.Service, "group", topics.Group(cfg.Group), "topics", names)
	err = r.poll(ctx)
	r.stopAll(r.allTPs(), true)
	cctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if cerr := cl.CommitMarkedOffsets(cctx); cerr != nil {
		cfg.Log.Warn("final commit failed", "err", cerr)
	}
	cl.Close()
	r.wg.Wait()
	if errors.Is(err, context.Canceled) && ctx.Err() != nil {
		return nil
	}
	return err
}

func (r *runner) poll(ctx context.Context) error {
	for {
		fetches := r.cl.PollRecords(ctx, r.cfg.MaxPollRecords)
		if fetches.IsClientClosed() || ctx.Err() != nil {
			return ctx.Err()
		}
		fetches.EachError(func(topic string, p int32, err error) {
			if errors.Is(err, context.Canceled) {
				return
			}
			r.cfg.Log.Warn("fetch error", "topic", topic, "partition", p, "err", err)
		})
		fetches.EachPartition(func(p kgo.FetchTopicPartition) {
			if len(p.Records) == 0 {
				return
			}
			key := tp{p.Topic, p.Partition}
			r.mu.Lock()
			w := r.workers[key]
			if w == nil {
				// Records of a partition that was revoked meanwhile: its new owner reads them again.
				r.mu.Unlock()
				return
			}
			r.mu.Unlock()
			w.push(p.Records)
		})
	}
}

func (r *runner) assigned(_ context.Context, _ *kgo.Client, assigned map[string][]int32) {
	r.mu.Lock()
	defer r.mu.Unlock()
	for topic, parts := range assigned {
		for _, p := range parts {
			key := tp{topic, p}
			if r.workers[key] != nil {
				continue
			}
			w := &worker{r: r, tp: key, done: make(chan struct{})}
			w.cond = sync.NewCond(&w.mu)
			w.ctx, w.cancel = context.WithCancel(context.Background())
			r.workers[key] = w
			r.wg.Add(1)
			go w.loop()
		}
	}
	r.cfg.Log.Info("partitions assigned", "group", topics.Group(r.cfg.Group), "assigned", assigned)
}

func (r *runner) revoked(ctx context.Context, cl *kgo.Client, revoked map[string][]int32) {
	var keys []tp
	for topic, parts := range revoked {
		for _, p := range parts {
			keys = append(keys, tp{topic, p})
		}
	}
	r.stopAll(keys, false)
	if err := cl.CommitMarkedOffsets(ctx); err != nil {
		r.cfg.Log.Warn("commit on revoke failed", "err", err)
	}
	r.cfg.Log.Info("partitions revoked", "group", topics.Group(r.cfg.Group), "revoked", revoked)
}

func (r *runner) lost(_ context.Context, _ *kgo.Client, lost map[string][]int32) {
	var keys []tp
	for topic, parts := range lost {
		for _, p := range parts {
			keys = append(keys, tp{topic, p})
		}
	}
	// Lost partitions cannot be committed: stop at once.
	r.stopAll(keys, true)
	r.cfg.Log.Warn("partitions lost", "group", topics.Group(r.cfg.Group), "lost", lost)
}

func (r *runner) allTPs() []tp {
	r.mu.Lock()
	defer r.mu.Unlock()
	out := make([]tp, 0, len(r.workers))
	for k := range r.workers {
		out = append(out, k)
	}
	return out
}

// stopAll stops the workers of keys: each finishes its current record (within RevokeGrace),
// unless now is set.
func (r *runner) stopAll(keys []tp, now bool) {
	r.mu.Lock()
	var ws []*worker
	for _, k := range keys {
		if w := r.workers[k]; w != nil {
			ws = append(ws, w)
			delete(r.workers, k)
		}
	}
	r.mu.Unlock()
	for _, w := range ws {
		w.mu.Lock()
		w.stop = true
		w.queue = nil
		w.cond.Broadcast()
		w.mu.Unlock()
		if now {
			w.cancel()
		}
	}
	for _, w := range ws {
		select {
		case <-w.done:
		case <-time.After(r.cfg.RevokeGrace):
			w.cancel()
			<-w.done
		}
	}
}

func (w *worker) push(recs []*kgo.Record) {
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.stop {
		return
	}
	w.queue = append(w.queue, recs...)
	if len(w.queue) > w.r.cfg.QueueHigh && !w.paused {
		w.paused = true
		w.r.cl.PauseFetchPartitions(map[string][]int32{w.tp.topic: {w.tp.partition}})
	}
	w.cond.Broadcast()
}

func (w *worker) take(max int) []*kgo.Record {
	w.mu.Lock()
	defer w.mu.Unlock()
	for len(w.queue) == 0 && !w.stop {
		w.cond.Wait()
	}
	if w.stop {
		return nil
	}
	n := len(w.queue)
	if n > max {
		n = max
	}
	out := w.queue[:n:n]
	w.queue = w.queue[n:]
	if w.paused && len(w.queue) < w.r.cfg.QueueHigh/2 {
		w.paused = false
		w.r.cl.ResumeFetchPartitions(map[string][]int32{w.tp.topic: {w.tp.partition}})
	}
	return out
}

func (w *worker) stopping() bool {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.stop
}

func (w *worker) loop() {
	defer w.r.wg.Done()
	defer close(w.done)
	defer w.cancel()
	max := 1
	if w.r.batch {
		max = 500
	}
	for {
		recs := w.take(max)
		if recs == nil {
			return
		}
		attempt := 0
		for len(recs) > 0 {
			done, err := w.r.proc.process(w.ctx, w, recs)
			recs = recs[done:]
			if err == nil {
				attempt = 0
				continue
			}
			if w.ctx.Err() != nil || w.stopping() {
				return
			}
			attempt++
			wait := backoff(w.r.cfg.RetryMin, w.r.cfg.RetryMax, attempt)
			rec := recs[0]
			metrics.Inc("consume_retries_total", topics.Strip(rec.Topic))
			w.r.cfg.Log.Warn("handler failed; retrying", "group", topics.Group(w.r.cfg.Group), "topic", rec.Topic,
				"partition", rec.Partition, "offset", rec.Offset, "attempt", attempt, "retry_in", wait.String(), "err", err)
			select {
			case <-time.After(wait):
			case <-w.ctx.Done():
				return
			}
			if w.stopping() {
				return
			}
		}
	}
}

func backoff(min, max time.Duration, attempt int) time.Duration {
	d := min
	for i := 1; i < attempt && d < max; i++ {
		d *= 2
	}
	if d > max {
		d = max
	}
	return d
}

// recordProcessor is Run's: one record, then its mark.
type recordProcessor struct {
	h Handler
}

func (p *recordProcessor) process(ctx context.Context, w *worker, recs []*kgo.Record) (int, error) {
	rec := recs[0]
	err := p.h(ctx, rec)
	if err != nil {
		if pe, ok := AsPermanent(err); ok && w.r.cfg.DLQ != nil {
			if derr := w.r.cfg.DLQ.Send(ctx, rec, pe.Reason, pe.Err); derr != nil {
				return 0, derr
			}
			metrics.Inc("consume_dead_letters_total", topics.Strip(rec.Topic)+" "+pe.Reason)
			w.r.cfg.Log.Info("dead-lettered", "group", topics.Group(w.r.cfg.Group), "topic", rec.Topic,
				"partition", rec.Partition, "offset", rec.Offset, "reason", pe.Reason, "err", pe.Err)
			err = nil
		} else {
			metrics.Inc("consume_errors_total", topics.Strip(rec.Topic))
			return 0, err
		}
	}
	w.r.cl.MarkCommitRecords(rec)
	metrics.Inc("consume_records_total", topics.Strip(rec.Topic))
	return 1, nil
}
