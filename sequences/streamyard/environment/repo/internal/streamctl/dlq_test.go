package streamctl

// inspect-dlq and dlq redrive on an in-memory cluster (ADR 0003, runbook dead-letter triage):
// letters of both envelopes, what each line says, the reason counts, and what a redrive
// re-produces and refuses.

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/dlq"
	"streamyard/pkg/topics"
)

const scGroup = "orders-sink"

// scLetters fills dlq.orders-sink with, in order: two invalid letters, an undecodable one, a late
// one, an envelope v1 letter and a record that is not a letter.
func scLetters(t *testing.T, e *scEnv) {
	t.Helper()
	w := e.DLQ(t, scGroup, "sy-orders")
	send := func(p int32, off int64, key, reason, msg string) {
		rec := &kgo.Record{Topic: topics.Topic("orders.v2"), Partition: p, Offset: off, Key: []byte(key), Value: []byte("value-" + key)}
		if err := w.Send(context.Background(), rec, reason, errors.New(msg)); err != nil {
			t.Fatal(err)
		}
	}
	send(1, 10, "207", dlq.ReasonInvalid, `invalid order: unknown store "919"`)
	send(1, 11, "207", dlq.ReasonInvalid, "invalid order: no lines")
	send(3, 400, "212", dlq.ReasonUndecodable, "decode (writer schema id 504): body: short buffer")
	send(4, 9, "209", dlq.ReasonLate, "window 2026-06-09T12:00:00Z closed")
	cl := e.Client(t)
	v1 := &kgo.Record{Topic: topics.DLQ(scGroup), Key: []byte("221"), Value: []byte("value-221"), Timestamp: time.Date(2026, 8, 3, 7, 0, 0, 0, time.UTC),
		Headers: []kgo.RecordHeader{{Key: "x-origin-topic", Value: []byte("orders.v2")}, {Key: "x-origin-partition", Value: []byte("5")},
			{Key: "x-origin-offset", Value: []byte("77")}, {Key: "x-error", Value: []byte("missing currency")}, {Key: "x-consumer", Value: []byte("sy-orders")}}}
	stray := &kgo.Record{Topic: topics.DLQ(scGroup), Value: []byte("produced by hand")}
	for _, r := range []*kgo.Record{v1, stray} {
		if err := cl.ProduceSync(context.Background(), r).FirstErr(); err != nil {
			t.Fatal(err)
		}
	}
}

func TestInspectDLQ(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 6})
	scLetters(t, e)
	code, out, errOut := scRun(t, "inspect-dlq", scGroup)
	if code != 0 {
		t.Fatalf("exit %d: %s", code, errOut)
	}
	lines := scLines(out)
	if len(lines) != 7 {
		t.Fatalf("output:\n%s", out)
	}
	first := lines[0]
	for _, want := range []string{"dlq.orders-sink/0@0 origin=orders.v2/1@10 reason=invalid consumer=sy-orders dead_at=",
		" envelope=v2 key=207 error=\"invalid order: unknown store \\\"919\\\"\""} {
		if !strings.Contains(first, want) {
			t.Errorf("first line %q lacks %q", first, want)
		}
	}
	if !strings.HasPrefix(lines[2], "dlq.orders-sink/0@2 origin=orders.v2/3@400 reason=undecodable ") {
		t.Errorf("line 3 %q", lines[2])
	}
	if want := "dlq.orders-sink/0@4 origin=orders.v2/5@77 reason=invalid consumer=sy-orders dead_at=2026-08-03T07:00:00Z envelope=v1 key=221 error=\"missing currency\""; lines[4] != want {
		t.Errorf("the v1 letter:\n%s\nwant\n%s", lines[4], want)
	}
	if lines[5] != "dlq.orders-sink/0@5: dlq: record has no envelope headers" {
		t.Errorf("the stray record: %q", lines[5])
	}
	if lines[6] != "6 letters, 3 invalid, 1 undecodable, 1 late" {
		t.Errorf("summary %q", lines[6])
	}
}

func TestInspectDLQFilters(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 6})
	scLetters(t, e)
	_, out, _ := scRun(t, "inspect-dlq", scGroup, "--reason", "invalid", "--count", "2")
	lines := scLines(out)
	if len(lines) != 4 || !strings.Contains(lines[0], "@0 ") || !strings.Contains(lines[1], "@1 ") ||
		!strings.Contains(lines[2], "record has no envelope headers") || lines[3] != "6 letters, 3 invalid, 1 undecodable, 1 late" {
		t.Fatalf("--reason invalid --count 2:\n%s", out)
	}
	_, out, _ = scRun(t, "inspect-dlq", "--reason", "late", scGroup)
	if lines := scLines(out); len(lines) != 3 || !strings.Contains(lines[0], "reason=late") {
		t.Fatalf("--reason late:\n%s", out)
	}
}

func TestInspectDLQOfAGroupWithoutADeadLetterTopic(t *testing.T) {
	newSCEnv(t, nil)
	code, _, errOut := scRun(t, "inspect-dlq", "preview-sink")
	// The broker refuses the offsets of a topic that does not exist; the error names it.
	if code != 1 || !strings.Contains(errOut, "dlq.preview-sink") {
		t.Fatalf("exit %d: %q", code, errOut)
	}
}

func TestInspectDLQOfAnEmptyTopic(t *testing.T) {
	e := newSCEnv(t, nil)
	e.CreateTopic(t, topics.DLQ("payments-sink"), 1, nil)
	code, out, _ := scRun(t, "inspect-dlq", "payments-sink")
	if code != 0 || out != "0 letters\n" {
		t.Fatalf("exit %d: %q", code, out)
	}
}

// Late letters are never redriven: their window has closed, and re-producing them would make
// them late again (ADR 0004).
func TestRedriveRefusesLateLetters(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 6})
	scLetters(t, e)
	code, _, errOut := scRun(t, "dlq", "redrive", scGroup, "--reason", "late")
	if code != 1 || errOut != "dlq redrive: late letters are never redriven: their window has closed (ADR 0004)\n" {
		t.Fatalf("exit %d: %q", code, errOut)
	}
}

func TestRedriveDryRun(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 6})
	scLetters(t, e)
	code, out, _ := scRun(t, "dlq", "redrive", scGroup, "--dry-run")
	want := []string{
		"would redrive dlq.orders-sink/0@0 to orders.v2",
		"would redrive dlq.orders-sink/0@1 to orders.v2",
		"would redrive dlq.orders-sink/0@2 to orders.v2",
		"would redrive dlq.orders-sink/0@4 to orders.v2",
		"dlq redrive: 4 letter(s) (dry run)",
	}
	if code != 0 || strings.Join(scLines(out), "\n") != strings.Join(want, "\n") {
		t.Fatalf("exit %d:\n%s", code, out)
	}
	for p := int32(0); p < 6; p++ {
		if n := len(e.Records(t, "orders.v2", p)); n != 0 {
			t.Fatalf("a dry run produced %d records to partition %d", n, p)
		}
	}
}

// A redrive re-produces the original key and value to the origin topic, marked with the letter it
// came from; the consumer then sees it as a new record.
func TestRedriveReproducesToTheOrigin(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 6})
	scLetters(t, e)
	code, out, errOut := scRun(t, "dlq", "redrive", scGroup, "--reason", "undecodable")
	if code != 0 || out != "dlq redrive: 1 letter(s) re-produced\n" {
		t.Fatalf("exit %d: %q %q", code, out, errOut)
	}
	var got []*kgo.Record
	for p := int32(0); p < 6; p++ {
		got = append(got, e.Records(t, "orders.v2", p)...)
	}
	if len(got) != 1 {
		t.Fatalf("%d records on orders.v2", len(got))
	}
	r := got[0]
	if string(r.Key) != "212" || string(r.Value) != "value-212" || consumetest.Header(r, "sy-redriven-from") != "dlq.orders-sink/0@2" {
		t.Fatalf("redriven record %+v", r)
	}
}

func TestRedriveInASandbox(t *testing.T) {
	e := newSCEnv(t, nil)
	t.Setenv("SY_NAMESPACE", "sbx1")
	e.CreateTopic(t, topics.Topic("orders.v2"), 6, nil)
	scLetters(t, e)
	code, out, errOut := scRun(t, "dlq", "redrive", scGroup, "--reason", "invalid")
	if code != 0 || out != "dlq redrive: 3 letter(s) re-produced\n" {
		t.Fatalf("exit %d: %q %q", code, out, errOut)
	}
	n := 0
	for p := int32(0); p < 6; p++ {
		for _, r := range e.Records(t, "sbx1.orders.v2", p) {
			n++
			if from := consumetest.Header(r, "sy-redriven-from"); !strings.HasPrefix(from, "dlq.orders-sink/0@") {
				t.Errorf("sy-redriven-from %q, want the letter's logical position", from)
			}
		}
	}
	if n != 3 {
		t.Fatalf("%d records redriven into sbx1.orders.v2, want 3", n)
	}
	if got := fmt.Sprint(len(e.Records(t, "sbx1.dlq.orders-sink", 0))); got != "6" {
		t.Fatalf("the letters themselves stay: %s", got)
	}
}
