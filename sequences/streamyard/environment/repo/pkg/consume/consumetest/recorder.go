package consumetest

import (
	"context"
	"fmt"
	"sort"
	"sync"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume"
)

// Recorder is a handler that remembers every call: which record, how many times it was tried,
// and which calls returned nil. It wraps an optional handler that decides the outcome, so a test
// can fail a record a number of times, block it on a Gate, or mark it permanent, and still ask
// afterwards what the runner did.
//
//	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
//		if r.Offset == 3 && rec.Attempts(r) < 3 {
//			return errors.New("database unavailable")
//		}
//		return nil
//	})
//	stop := c.Start(t, cfg, rec.Handle)
//	rec.WaitDone(t, 10, 5*time.Second)
//
// Offsets are recorded with the topic name as the handler saw it (in a namespace, prefixed).
type Recorder struct {
	fn consume.Handler

	mu       sync.Mutex
	calls    []Call
	attempts map[recKey]int
	done     map[TP][]int64
	inFlight int
	maxIn    int
	notify   chan struct{}
}

// TP is a topic and partition.
type TP struct {
	Topic     string
	Partition int32
}

func (t TP) String() string { return fmt.Sprintf("%s/%d", t.Topic, t.Partition) }

type recKey struct {
	tp     TP
	offset int64
}

// Call is one call of the handler.
type Call struct {
	TP      TP
	Offset  int64
	Key     []byte
	Value   []byte
	Attempt int // 1 for the first call with this record
	Err     error
	At      time.Time
}

// NewRecorder returns a recorder around fn (nil: every record succeeds).
func NewRecorder(fn consume.Handler) *Recorder {
	return &Recorder{fn: fn, attempts: map[recKey]int{}, done: map[TP][]int64{}, notify: make(chan struct{}, 1)}
}

// Handle is the consume.Handler to give the runner.
func (r *Recorder) Handle(ctx context.Context, rec *kgo.Record) error {
	k := recKey{TP{rec.Topic, rec.Partition}, rec.Offset}
	r.mu.Lock()
	r.attempts[k]++
	attempt := r.attempts[k]
	r.inFlight++
	if r.inFlight > r.maxIn {
		r.maxIn = r.inFlight
	}
	r.mu.Unlock()

	var err error
	if r.fn != nil {
		err = r.fn(ctx, rec)
	}

	r.mu.Lock()
	r.inFlight--
	r.calls = append(r.calls, Call{TP: k.tp, Offset: rec.Offset, Key: rec.Key, Value: rec.Value, Attempt: attempt, Err: err, At: time.Now()})
	if err == nil {
		r.done[k.tp] = append(r.done[k.tp], rec.Offset)
	}
	r.mu.Unlock()
	select {
	case r.notify <- struct{}{}:
	default:
	}
	return err
}

// Attempts returns how many times the handler has been entered with rec (including a call that
// is still running).
func (r *Recorder) Attempts(rec *kgo.Record) int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.attempts[recKey{TP{rec.Topic, rec.Partition}, rec.Offset}]
}

// AttemptsAt returns how many times the handler has been entered with the record at an offset.
func (r *Recorder) AttemptsAt(topic string, partition int32, offset int64) int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.attempts[recKey{TP{topic, partition}, offset}]
}

// Calls returns every finished call, in the order they finished.
func (r *Recorder) Calls() []Call {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]Call(nil), r.calls...)
}

// Done returns the offsets of a partition whose handler returned nil, in the order they did. An
// offset handled twice (a redelivery) appears twice.
func (r *Recorder) Done(topic string, partition int32) []int64 {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]int64(nil), r.done[TP{topic, partition}]...)
}

// DoneCount is the number of successful calls on every partition.
func (r *Recorder) DoneCount() int {
	r.mu.Lock()
	defer r.mu.Unlock()
	n := 0
	for _, offs := range r.done {
		n += len(offs)
	}
	return n
}

// Distinct returns the distinct offsets of a partition handled successfully, sorted.
func (r *Recorder) Distinct(topic string, partition int32) []int64 {
	seen := map[int64]bool{}
	var out []int64
	for _, o := range r.Done(topic, partition) {
		if !seen[o] {
			seen[o] = true
			out = append(out, o)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i] < out[j] })
	return out
}

// Partitions returns every partition the handler succeeded on.
func (r *Recorder) Partitions() []TP {
	r.mu.Lock()
	defer r.mu.Unlock()
	out := make([]TP, 0, len(r.done))
	for tp := range r.done {
		out = append(out, tp)
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Topic != out[j].Topic {
			return out[i].Topic < out[j].Topic
		}
		return out[i].Partition < out[j].Partition
	})
	return out
}

// MaxInFlight is the largest number of handler calls that ran at the same time.
func (r *Recorder) MaxInFlight() int {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.maxIn
}

// WaitDone waits until at least n calls have succeeded, over every partition.
func (r *Recorder) WaitDone(t testing.TB, n int, timeout time.Duration) {
	t.Helper()
	r.waitFor(t, timeout, func() bool { return r.DoneCount() >= n },
		func() string { return fmt.Sprintf("%d of %d records handled", r.DoneCount(), n) })
}

// WaitDistinct waits until every offset below end of a partition has been handled successfully
// at least once.
func (r *Recorder) WaitDistinct(t testing.TB, topic string, partition int32, end int64, timeout time.Duration) {
	t.Helper()
	r.waitFor(t, timeout, func() bool { return int64(len(r.Distinct(topic, partition))) >= end },
		func() string {
			return fmt.Sprintf("%s/%d: %d of %d offsets handled", topic, partition, len(r.Distinct(topic, partition)), end)
		})
}

// WaitAttempts waits until the handler has been entered at least n times with one record.
func (r *Recorder) WaitAttempts(t testing.TB, topic string, partition int32, offset int64, n int, timeout time.Duration) {
	t.Helper()
	r.waitFor(t, timeout, func() bool { return r.AttemptsAt(topic, partition, offset) >= n },
		func() string {
			return fmt.Sprintf("%s/%d@%d: %d of %d attempts", topic, partition, offset, r.AttemptsAt(topic, partition, offset), n)
		})
}

func (r *Recorder) waitFor(t testing.TB, timeout time.Duration, ok func() bool, state func() string) {
	t.Helper()
	deadline := time.NewTimer(timeout)
	defer deadline.Stop()
	tick := time.NewTicker(25 * time.Millisecond)
	defer tick.Stop()
	for !ok() {
		select {
		case <-r.notify:
		case <-tick.C:
		case <-deadline.C:
			t.Fatalf("timed out after %s: %s", timeout, state())
		}
	}
}
