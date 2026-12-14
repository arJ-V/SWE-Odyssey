package consume_test

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"strconv"
	"sync/atomic"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume"
	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/dlq"
	"streamyard/pkg/topics"
)

// The runner's contract (ADR 0002, pkg/consume/run.go): commit after the handler, one worker per
// partition, transient errors retried, permanent errors dead-lettered before the offset moves,
// marked offsets committed on revoke. These tests run it against kfake (consumetest); the
// handlers' errors are their own: plain errors, and consume.Permanent with a reason.

const wait = 10 * time.Second

func quiet() *slog.Logger { return slog.New(slog.NewTextHandler(io.Discard, nil)) }

// commitEvery is the shortest auto-commit interval franz-go accepts. consumetest's Fast would
// choose 50 ms for a zero interval, which the client refuses, so every config here sets it.
const commitEvery = 100 * time.Millisecond

func cfgFor(group string, ts ...string) consume.Config {
	return consume.Config{Service: "sy-test", Group: group, Topics: ts, Log: quiet(), CommitInterval: commitEvery}
}

var errDown = errors.New("database unavailable")

func TestRunRequiresGroupAndTopics(t *testing.T) {
	consumetest.New(t, nil)
	for _, cfg := range []consume.Config{
		{Topics: []string{"orders.v2"}, Log: quiet()},
		{Group: "orders-sink", Log: quiet()},
	} {
		err := consume.Run(context.Background(), cfg, func(context.Context, *kgo.Record) error { return nil })
		if err == nil {
			t.Errorf("Run(group %q, topics %v) = nil, want an error", cfg.Group, cfg.Topics)
		}
	}
}

func TestRunHandlesEveryRecordInPartitionOrderAndCommitsPastIt(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 3})
	for p := int32(0); p < 3; p++ {
		c.ProduceN(t, "orders.v2", p, 5, consumetest.Values(fmt.Sprintf("p%d-", p)))
	}
	rec := consumetest.NewRecorder(nil)
	stop := c.Start(t, cfgFor("orders-sink", "orders.v2"), rec.Handle)
	rec.WaitDone(t, 15, wait)
	c.WaitCommitted(t, "orders-sink", "orders.v2", map[int32]int64{0: 5, 1: 5, 2: 5}, wait)
	stop()
	for p := int32(0); p < 3; p++ {
		got := rec.Done("orders.v2", p)
		if len(got) != 5 {
			t.Fatalf("partition %d: handled %v, want offsets 0..4 once each", p, got)
		}
		for i, o := range got {
			if o != int64(i) {
				t.Errorf("partition %d: offset %d handled in position %d (want partition order)", p, o, i)
			}
		}
	}
	got := c.Committed(t, "orders-sink", "orders.v2")
	for p := int32(0); p < 3; p++ {
		if got[p] != 5 {
			t.Errorf("partition %d committed at %d, want 5 (the next offset to read)", p, got[p])
		}
	}
}

func TestRunCommitsOnlyAfterTheHandlerReturns(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"payments.v1": 1})
	c.ProduceN(t, "payments.v1", 0, 5, consumetest.Values("pay-"))
	gate := consumetest.NewGate()
	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Offset == 2 {
			return gate.Enter(ctx)
		}
		return nil
	})
	cfg := cfgFor("payments-sink", "payments.v1")
	stop := c.Start(t, cfg, rec.Handle)
	gate.Wait(t, 1, wait)
	c.WaitCommitted(t, "payments-sink", "payments.v1", map[int32]int64{0: 2}, wait)
	// Several commit intervals pass while offset 2 is in the handler: the commit must not pass it.
	time.Sleep(10 * c.Fast(cfg).CommitInterval)
	if got := c.Committed(t, "payments-sink", "payments.v1")[0]; got != 2 {
		t.Fatalf("committed %d while offset 2 was still in its handler, want 2", got)
	}
	if n := len(rec.Done("payments.v1", 0)); n != 2 {
		t.Fatalf("%d records finished while offset 2 was held, want 2 (offsets after it wait)", n)
	}
	gate.Open()
	c.WaitCommitted(t, "payments-sink", "payments.v1", map[int32]int64{0: 5}, wait)
	stop()
}

func TestRunRetriesATransientErrorInPlace(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"refunds.v1": 1})
	c.ProduceN(t, "refunds.v1", 0, 4, consumetest.Values("refund-"))
	var rec *consumetest.Recorder
	rec = consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Offset == 1 && rec.Attempts(r) <= 3 {
			return fmt.Errorf("insert refund: %w", errDown)
		}
		return nil
	})
	stop := c.Start(t, cfgFor("refunds-sink", "refunds.v1"), rec.Handle)
	c.WaitCommitted(t, "refunds-sink", "refunds.v1", map[int32]int64{0: 4}, wait)
	stop()
	if got := rec.AttemptsAt("refunds.v1", 0, 1); got != 4 {
		t.Errorf("offset 1 was tried %d times, want 4 (three failures, then success)", got)
	}
	if got := rec.Done("refunds.v1", 0); fmt.Sprint(got) != "[0 1 2 3]" {
		t.Errorf("handled %v, want [0 1 2 3]: a retried record holds the records after it", got)
	}
	for _, call := range rec.Calls() {
		if call.Offset == 2 && call.Attempt == 1 {
			for _, earlier := range rec.Calls() {
				if earlier.Offset == 1 && earlier.Err == nil && earlier.At.After(call.At) {
					t.Errorf("offset 2 was handled before offset 1 succeeded")
				}
			}
		}
	}
}

func TestRunTransientErrorHoldsOnlyItsPartition(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 2})
	c.ProduceN(t, "orders.v2", 0, 3, consumetest.Values("a-"))
	c.ProduceN(t, "orders.v2", 1, 6, consumetest.Values("b-"))
	var healthy atomic.Bool
	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Partition == 0 && !healthy.Load() {
			return errDown
		}
		return nil
	})
	stop := c.Start(t, cfgFor("orders-sink", "orders.v2"), rec.Handle)
	c.WaitCommitted(t, "orders-sink", "orders.v2", map[int32]int64{1: 6}, wait)
	rec.WaitAttempts(t, "orders.v2", 0, 0, 3, wait)
	if got := c.Committed(t, "orders-sink", "orders.v2")[0]; got > 0 {
		t.Fatalf("partition 0 committed at %d while its first record kept failing", got)
	}
	if got := rec.Done("orders.v2", 0); len(got) != 0 {
		t.Fatalf("partition 0 handled %v while offset 0 kept failing", got)
	}
	healthy.Store(true)
	c.WaitCommitted(t, "orders-sink", "orders.v2", map[int32]int64{0: 3, 1: 6}, wait)
	stop()
}

func TestRunPermanentErrorIsDeadLetteredAndTheOffsetMovesOn(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"payments.v1": 2})
	c.ProduceN(t, "payments.v1", 1, 4, func(i int) ([]byte, []byte) {
		return []byte("O-4100" + strconv.Itoa(i)), []byte("payment " + strconv.Itoa(i))
	})
	cfg := cfgFor("payments-sink", "payments.v1")
	cfg.Service = "sy-payments"
	cfg.DLQ = c.DLQ(t, cfg.Group, cfg.Service)
	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Offset == 2 {
			return consume.Permanent(dlq.ReasonInvalid, errors.New("amount_minor is negative"))
		}
		return nil
	})
	before := time.Now().UTC().Add(-time.Second)
	stop := c.Start(t, cfg, rec.Handle)
	c.WaitCommitted(t, "payments-sink", "payments.v1", map[int32]int64{1: 4}, wait)
	stop()

	if got := rec.AttemptsAt("payments.v1", 1, 2); got != 1 {
		t.Errorf("the permanent record was tried %d times, want 1 (permanent errors are not retried)", got)
	}
	letters := c.Letters(t, "payments-sink")
	if len(letters) != 1 {
		t.Fatalf("%d letters on %s, want 1", len(letters), topics.DLQ("payments-sink"))
	}
	l := letters[0]
	if l.Envelope != 2 {
		t.Errorf("envelope v%d, want v2", l.Envelope)
	}
	if l.OriginTopic != "payments.v1" || l.OriginPartition != 1 || l.OriginOffset != 2 {
		t.Errorf("origin %s/%d@%d, want payments.v1/1@2", l.OriginTopic, l.OriginPartition, l.OriginOffset)
	}
	if l.Reason != dlq.ReasonInvalid {
		t.Errorf("reason %q, want %q", l.Reason, dlq.ReasonInvalid)
	}
	if l.Error != "amount_minor is negative" {
		t.Errorf("error %q, want the handler's cause without the reason prefix", l.Error)
	}
	if l.Consumer != "sy-payments" {
		t.Errorf("consumer %q, want sy-payments", l.Consumer)
	}
	if string(l.Key) != "O-41002" || string(l.Value) != "payment 2" {
		t.Errorf("letter carries key %q value %q, want the original record's bytes", l.Key, l.Value)
	}
	if l.DeadAt.Before(before) || l.DeadAt.Location() != time.UTC {
		t.Errorf("dead-at %v, want a UTC time from this run", l.DeadAt)
	}
}

func TestRunPermanentErrorWithoutADeadLetterWriterHoldsThePartition(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"payments.v1": 2})
	c.ProduceN(t, "payments.v1", 0, 3, consumetest.Values("a-"))
	c.ProduceN(t, "payments.v1", 1, 3, consumetest.Values("b-"))
	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Partition == 0 && r.Offset == 1 {
			return consume.Permanent(dlq.ReasonInvalid, errors.New("unknown store 901"))
		}
		return nil
	})
	stop := c.Start(t, cfgFor("payments-sink", "payments.v1"), rec.Handle)
	c.WaitCommitted(t, "payments-sink", "payments.v1", map[int32]int64{0: 1, 1: 3}, wait)
	rec.WaitAttempts(t, "payments.v1", 0, 1, 3, wait)
	stop()
	if got := c.Committed(t, "payments-sink", "payments.v1")[0]; got != 1 {
		t.Errorf("partition 0 committed at %d, want 1: with no dead-letter writer a record is never dropped", got)
	}
	if got := rec.Done("payments.v1", 0); fmt.Sprint(got) != "[0]" {
		t.Errorf("partition 0 handled %v, want [0]", got)
	}
}

func TestRunPermanentErrorWithAnUnknownReasonIsNotDropped(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"payments.v1": 1})
	c.ProduceN(t, "payments.v1", 0, 2, consumetest.Values("a-"))
	cfg := cfgFor("payments-sink", "payments.v1")
	cfg.DLQ = c.DLQ(t, cfg.Group, cfg.Service)
	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Offset == 0 {
			return consume.Permanent("stale", errors.New("an older version of the payment"))
		}
		return nil
	})
	stop := c.Start(t, cfg, rec.Handle)
	rec.WaitAttempts(t, "payments.v1", 0, 0, 3, wait)
	stop()
	if got := c.Committed(t, "payments-sink", "payments.v1")[0]; got > 0 {
		t.Errorf("committed %d: a letter the writer refused must not let the offset move", got)
	}
	if n := c.HighWatermarks(t, topics.DLQ("payments-sink"))[0]; n != 0 {
		t.Errorf("%d letters written with a reason outside invalid|undecodable|late", n)
	}
}

func TestRunDoesNotCommitPastARecordWhoseLetterIsNotAcknowledged(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 1})
	c.ProduceN(t, "orders.v2", 0, 3, consumetest.Values("o-"))
	cfg := cfgFor("orders-sink", "orders.v2")
	// The dead-letter topic does not exist yet: every Send fails until it does.
	prod := c.Client(t, kgo.RecordDeliveryTimeout(time.Second), kgo.MetadataMinAge(20*time.Millisecond),
		kgo.UnknownTopicRetries(1))
	cfg.DLQ = dlq.NewWriter(prod, cfg.Group, cfg.Service)
	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Offset == 1 {
			return consume.Permanent(dlq.ReasonInvalid, errors.New("no lines"))
		}
		return nil
	})
	stop := c.Start(t, cfg, rec.Handle)
	rec.WaitAttempts(t, "orders.v2", 0, 1, 2, wait)
	if got := c.Committed(t, "orders-sink", "orders.v2")[0]; got > 1 {
		t.Fatalf("committed %d before the letter for offset 1 was acknowledged", got)
	}
	c.CreateTopic(t, topics.DLQ(cfg.Group), 1, nil)
	c.WaitCommitted(t, "orders-sink", "orders.v2", map[int32]int64{0: 3}, wait)
	stop()
	letters := c.Letters(t, cfg.Group)
	if len(letters) != 1 || letters[0].OriginOffset != 1 {
		t.Fatalf("letters %+v, want one for offset 1", letters)
	}
}

func TestRunWorkersOfPartitionsRunConcurrently(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 3})
	for p := int32(0); p < 3; p++ {
		c.ProduceN(t, "orders.v2", p, 2, consumetest.Values("x-"))
	}
	gate := consumetest.NewGate()
	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error { return gate.Enter(ctx) })
	stop := c.Start(t, cfgFor("orders-sink", "orders.v2"), rec.Handle)
	gate.Wait(t, 3, wait) // one handler per partition at once
	gate.Open()
	c.WaitCommitted(t, "orders-sink", "orders.v2", map[int32]int64{0: 2, 1: 2, 2: 2}, wait)
	stop()
	if got := rec.MaxInFlight(); got != 3 {
		t.Errorf("at most %d handlers ran at once, want 3 (one worker per partition, one record at a time each)", got)
	}
}

func TestRunStopCommitsWhatFinishedAndARestartResumesThere(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 1})
	c.ProduceN(t, "orders.v2", 0, 10, consumetest.Values("o-"))
	gate := consumetest.NewGate()
	first := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Offset == 4 {
			return gate.Enter(ctx) // never opened: the stop interrupts it
		}
		return nil
	})
	cfg := cfgFor("orders-sink", "orders.v2")
	stop := c.Start(t, cfg, first.Handle)
	gate.Wait(t, 1, wait)
	stop()
	if got := c.Committed(t, "orders-sink", "orders.v2")[0]; got != 4 {
		t.Fatalf("after a stop with offset 4 unfinished, committed %d, want 4", got)
	}

	second := consumetest.NewRecorder(nil)
	stop = c.Start(t, cfg, second.Handle)
	c.WaitCommitted(t, "orders-sink", "orders.v2", map[int32]int64{0: 10}, wait)
	stop()
	if got := second.Done("orders.v2", 0); fmt.Sprint(got) != "[4 5 6 7 8 9]" {
		t.Errorf("the restarted consumer handled %v, want [4 5 6 7 8 9]", got)
	}
}

func TestRunRevokeLetsTheRecordInHandFinishAndCommitsIt(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 2})
	c.ProduceN(t, "orders.v2", 0, 6, consumetest.Values("a-"))
	c.ProduceN(t, "orders.v2", 1, 6, consumetest.Values("b-"))
	gate := consumetest.NewGate()
	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Offset == 2 {
			return gate.Enter(ctx)
		}
		return nil
	})
	cfg := cfgFor("orders-sink", "orders.v2")
	cfg.RevokeGrace = 5 * time.Second
	c.StartMember(t, "first", cfg, rec.Handle)
	gate.Wait(t, 2, wait) // offset 2 of both partitions is in its handler

	// A second replica joins; the group rebalances while the first holds both records.
	c.StartMember(t, "second", cfg, rec.Handle)
	c.WaitState(t, "orders-sink", wait, "PreparingRebalance", "CompletingRebalance")
	gate.Open()
	c.WaitMembers(t, "orders-sink", 2, wait)
	c.WaitCommitted(t, "orders-sink", "orders.v2", map[int32]int64{0: 6, 1: 6}, wait)

	for p := int32(0); p < 2; p++ {
		done := rec.Done("orders.v2", p)
		if got := rec.Distinct("orders.v2", p); len(got) != 6 {
			t.Errorf("partition %d: handled %v, want every offset 0..5", p, got)
		}
		if rec.AttemptsAt("orders.v2", p, 2) != 1 {
			t.Errorf("partition %d: the record in hand at the rebalance was handled %d times, want once (it finished and was committed on revoke)",
				p, rec.AttemptsAt("orders.v2", p, 2))
		}
		if len(done) != 6 {
			t.Errorf("partition %d: %d successful calls for 6 records (%v): the handover was not at the last finished record", p, len(done), done)
		}
	}
}

func TestRunRevokeGraceInterruptsAStuckHandler(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 1})
	c.ProduceN(t, "orders.v2", 0, 3, consumetest.Values("o-"))
	var interrupted atomic.Int32
	stuck := make(chan struct{})
	t.Cleanup(func() { close(stuck) })
	cfg := cfgFor("orders-sink", "orders.v2")
	cfg.RevokeGrace = 200 * time.Millisecond
	first := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Offset == 1 {
			select {
			case <-ctx.Done():
				interrupted.Add(1)
				return ctx.Err()
			case <-stuck:
				return nil
			}
		}
		return nil
	})
	c.StartMember(t, "first", cfg, first.Handle)
	first.WaitAttempts(t, "orders.v2", 0, 1, 1, wait)

	second := consumetest.NewRecorder(nil)
	c.StartMember(t, "second", cfg, second.Handle)
	deadline := time.Now().Add(wait)
	for interrupted.Load() == 0 {
		if time.Now().After(deadline) {
			t.Fatal("the handler held past the revoke grace was not cancelled")
		}
		time.Sleep(20 * time.Millisecond)
	}
	c.WaitState(t, "orders-sink", wait, "Stable")
	// Whichever member owns the partition now, offset 1 was not committed by the first and is
	// handled again.
	deadline = time.Now().Add(wait)
	for first.AttemptsAt("orders.v2", 0, 1)+second.AttemptsAt("orders.v2", 0, 1) < 2 {
		if time.Now().After(deadline) {
			t.Fatal("offset 1 was never delivered again after its handler was interrupted")
		}
		time.Sleep(20 * time.Millisecond)
	}
	if got := c.Committed(t, "orders-sink", "orders.v2")[0]; got > 1 && len(second.Done("orders.v2", 0)) == 0 {
		t.Errorf("committed %d although offset 1 never finished", got)
	}
}

func TestRunStartsAtSeededOffsets(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 2})
	c.ProduceN(t, "orders.v2", 0, 8, consumetest.Values("a-"))
	c.ProduceN(t, "orders.v2", 1, 8, consumetest.Values("b-"))
	// As a group.seek ops step leaves a group that is not running.
	c.Seed(t, "orders-sink", "orders.v2", map[int32]int64{0: 5, 1: 8}, "seek")
	rec := consumetest.NewRecorder(nil)
	stop := c.Start(t, cfgFor("orders-sink", "orders.v2"), rec.Handle)
	c.WaitCommitted(t, "orders-sink", "orders.v2", map[int32]int64{0: 8}, wait)
	stop()
	if got := rec.Done("orders.v2", 0); fmt.Sprint(got) != "[5 6 7]" {
		t.Errorf("partition 0 handled %v, want [5 6 7]", got)
	}
	if got := rec.Done("orders.v2", 1); len(got) != 0 {
		t.Errorf("partition 1 handled %v, want nothing (seeded at its end)", got)
	}
}

func TestRunStartLatestSkipsWhatWasThereBefore(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 1})
	c.ProduceN(t, "orders.v2", 0, 5, consumetest.Values("old-"))
	cfg := cfgFor("orders-preview", "orders.v2")
	cfg.Start = consume.Latest
	rec := consumetest.NewRecorder(nil)
	stop := c.Start(t, cfg, rec.Handle)
	deadline := time.Now().Add(wait)
	for rec.DoneCount() == 0 {
		if time.Now().After(deadline) {
			t.Fatal("no record produced after the start was handled")
		}
		c.Produce(t, "orders.v2", 0, []byte("k"), []byte("new"))
		time.Sleep(50 * time.Millisecond)
	}
	stop()
	for _, o := range rec.Done("orders.v2", 0) {
		if o < 5 {
			t.Errorf("offset %d (written before the group existed) handled with Start: Latest", o)
		}
	}
}

func TestRunEarliestIsTheDefaultStart(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 1})
	c.ProduceN(t, "orders.v2", 0, 3, consumetest.Values("o-"))
	rec := consumetest.NewRecorder(nil)
	stop := c.Start(t, cfgFor("orders-sink", "orders.v2"), rec.Handle)
	rec.WaitDone(t, 3, wait)
	stop()
	if got := rec.Done("orders.v2", 0); fmt.Sprint(got) != "[0 1 2]" {
		t.Errorf("handled %v, want [0 1 2]", got)
	}
}

func TestRunPausesAFullQueueAndResumesIt(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"payments.v1": 1})
	c.ProduceN(t, "payments.v1", 0, 400, consumetest.Values("p-"))
	cfg := cfgFor("payments-sink", "payments.v1")
	cfg.QueueHigh = 20
	cfg.MaxPollRecords = 50
	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Offset%50 == 0 {
			time.Sleep(5 * time.Millisecond)
		}
		return nil
	})
	stop := c.Start(t, cfg, rec.Handle)
	c.WaitCommitted(t, "payments-sink", "payments.v1", map[int32]int64{0: 400}, wait)
	stop()
	got := rec.Done("payments.v1", 0)
	if len(got) != 400 {
		t.Fatalf("handled %d records, want 400", len(got))
	}
	for i, o := range got {
		if o != int64(i) {
			t.Fatalf("offset %d handled in position %d: pausing lost or reordered records", o, i)
		}
	}
}

func TestRunUsesTheNamespace(t *testing.T) {
	c := consumetest.New(t, nil)
	t.Setenv("SY_NAMESPACE", "sbx1")
	c.CreateTopic(t, "orders.v2", 1, nil)
	c.CreateTopic(t, topics.Topic("orders.v2"), 1, nil)
	c.ProduceN(t, "orders.v2", 0, 3, consumetest.Values("prod-"))
	c.ProduceN(t, topics.Topic("orders.v2"), 0, 2, consumetest.Values("sbx-"))

	cfg := cfgFor("orders-sink", "orders.v2")
	cfg.DLQ = c.DLQ(t, cfg.Group, cfg.Service)
	rec := consumetest.NewRecorder(func(ctx context.Context, r *kgo.Record) error {
		if r.Offset == 1 {
			return consume.Permanent(dlq.ReasonLate, errors.New("window closed"))
		}
		return nil
	})
	stop := c.Start(t, cfg, rec.Handle)
	c.WaitCommitted(t, "sbx1.orders-sink", "sbx1.orders.v2", map[int32]int64{0: 2}, wait)
	stop()

	if got := rec.Partitions(); len(got) != 1 || got[0].Topic != "sbx1.orders.v2" {
		t.Errorf("handled partitions %v, want only sbx1.orders.v2/0", got)
	}
	if got := c.Committed(t, "orders-sink", "orders.v2"); len(got) != 0 {
		t.Errorf("the un-namespaced group has offsets %v; a sandbox must not touch it", got)
	}
	letters := c.Letters(t, "orders-sink")
	if len(letters) != 1 {
		t.Fatalf("%d letters on %s, want 1", len(letters), topics.DLQ("orders-sink"))
	}
	if letters[0].Topic != "sbx1.dlq.orders-sink" {
		t.Errorf("letter on %s, want sbx1.dlq.orders-sink", letters[0].Topic)
	}
	if letters[0].OriginTopic != "orders.v2" {
		t.Errorf("origin topic %q, want the logical name orders.v2", letters[0].OriginTopic)
	}
}

func TestRunReturnsNilWhenItsContextIsCancelled(t *testing.T) {
	c := consumetest.New(t, map[string]int32{"orders.v2": 1})
	c.ProduceN(t, "orders.v2", 0, 2, consumetest.Values("o-"))
	rec := consumetest.NewRecorder(nil)
	ctx, cancel := context.WithCancel(context.Background())
	errc := make(chan error, 1)
	cfg := c.Fast(cfgFor("orders-sink", "orders.v2"))
	go func() { errc <- consume.Run(ctx, cfg, rec.Handle) }()
	rec.WaitDone(t, 2, wait)
	cancel()
	select {
	case err := <-errc:
		if err != nil {
			t.Errorf("Run after cancel = %v, want nil", err)
		}
	case <-time.After(wait):
		t.Fatal("Run did not return after its context was cancelled")
	}
	if got := c.Committed(t, "orders-sink", "orders.v2")[0]; got != 2 {
		t.Errorf("committed %d after a clean stop, want 2", got)
	}
}
