package streamctl

// topics show, groups report, lag and dlq stats on an in-memory cluster: the columns people and
// scripts read, the declared-versus-live comparison, the broker times of a backlog, waiting for a
// group to catch up, and letter counts.

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"
)

// xOrders fills orders.v2 (3 partitions) with 5, 3 and 0 records one minute apart from base, and
// commits orders-sink at 2, 3 and 0.
func xOrders(t *testing.T, e *scEnv, base time.Time) {
	t.Helper()
	cl := e.Client(t, kgo.RecordPartitioner(kgo.ManualPartitioner()))
	for p, n := range []int{5, 3, 0} {
		for i := 0; i < n; i++ {
			r := &kgo.Record{Topic: "orders.v2", Partition: int32(p), Key: []byte("207"), Value: []byte("x"),
				Timestamp: base.Add(time.Duration(p*10+i) * time.Minute)}
			if err := cl.ProduceSync(context.Background(), r).FirstErr(); err != nil {
				t.Fatal(err)
			}
		}
	}
	e.Seed(t, "orders-sink", "orders.v2", map[int32]int64{0: 2, 1: 3, 2: 0}, "0951_seek_test")
}

func xRow(out, first string) []string {
	for _, l := range scLines(out) {
		if f := strings.Fields(l); len(f) > 0 && f[0] == first {
			return f
		}
	}
	return nil
}

func TestTopicsShow(t *testing.T) {
	e := newSCEnv(t, nil)
	e.CreateTopic(t, "refunds.v1", 3, map[string]string{"retention.ms": "604800000", "retention.bytes": "-1",
		"segment.bytes": "1073741824", "segment.ms": "2592000000"})
	e.ProduceN(t, "refunds.v1", 1, 4, func(i int) ([]byte, []byte) { return []byte("O-41001"), []byte("r") })
	e.Seed(t, "refunds-sink", "refunds.v1", map[int32]int64{1: 1}, "")
	code, out, errOut := scRun(t, "topics", "show", "refunds.v1")
	if code != 0 {
		t.Fatalf("exit %d: %s", code, errOut)
	}
	for _, want := range []string{
		"topic refunds.v1\n",
		"declared    topics/topics.yaml: 3 partitions, key order_id, value refunds.v1-value, owner streaming-data, managed by deploy\n",
		"cleanup     delete: records are deleted after 7d\n",
		"drift       retention.ms is 604800000 on the cluster, -1 in topics/topics.yaml\n",
		"partitions (3)\n",
		"  total 4 records, ",
		"groups with committed offsets on it\n",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("output lacks %q:\n%s", want, out)
		}
	}
	if f := xRow(out, "retention.ms"); len(f) != 4 || f[1] != "604800000" || f[2] != "topic" || f[3] != "-1" {
		t.Errorf("retention.ms row %v", f)
	}
	if f := xRow(out, "1"); len(f) < 10 || f[4] != "0" || f[5] != "4" || f[6] != "4" {
		t.Errorf("partition 1 row %v", f)
	}
	if f := xRow(out, "refunds-sink"); len(f) != 5 || f[3] != "1" || f[4] != "3" {
		t.Errorf("group row %v", f)
	}
}

func TestTopicsShowOfOtherTopics(t *testing.T) {
	e := newSCEnv(t, nil)
	e.CreateTopic(t, "prices.latest", 2, map[string]string{"cleanup.policy": "compact"})
	e.CreateTopic(t, "dlq.payments-sink", 1, nil)
	code, out, _ := scRun(t, "topics", "show", "prices.latest")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	for _, want := range []string{"declared    not declared in topics/topics.yaml or deploy/dlq.yaml\n",
		"compact: only the latest record per key is kept", "OFFSETS", "groups      none has committed offsets on it\n"} {
		if !strings.Contains(out, want) {
			t.Errorf("output lacks %q:\n%s", want, out)
		}
	}
	if strings.Contains(out, "drift") {
		t.Errorf("an undeclared topic has nothing to drift from:\n%s", out)
	}
	if _, out, _ = scRun(t, "topics", "show", "dlq.payments-sink"); !strings.Contains(out, "declared    deploy/dlq.yaml: dead-letter topic of group payments-sink, owner streaming-data\n") {
		t.Errorf("dead-letter topic:\n%s", out)
	}
	code, out, _ = scRun(t, "topics", "show", "returns.v1")
	if code != 1 || out != "topic returns.v1: not on the cluster\nrepository  not declared in topics/topics.yaml or deploy/dlq.yaml\n" {
		t.Errorf("a missing topic: exit %d\n%s", code, out)
	}
	if code, _, errOut := scRun(t, "topics", "show"); code != 2 || !strings.Contains(errOut, "usage: streamctl topics show TOPIC") {
		t.Errorf("no topic: %d %q", code, errOut)
	}
}

func TestGroupsReport(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 3})
	base := time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)
	xOrders(t, e, base)
	code, out, errOut := scRun(t, "groups", "report", "orders-sink")
	if code != 0 {
		t.Fatalf("exit %d: %s", code, errOut)
	}
	lines := scLines(out)
	if lines[0] != "group orders-sink (sy-orders): Empty, 0 member(s)" {
		t.Errorf("header %q", lines[0])
	}
	want := map[string]string{
		"0": "orders.v2 0 2 - 0 5 3 - 2026-06-09T12:01:00Z 2026-06-09T12:04:00Z 3m00s 0951_seek_test",
		"1": "orders.v2 1 3 - 0 3 0 - 2026-06-09T12:12:00Z 2026-06-09T12:12:00Z 0s 0951_seek_test",
		"2": "orders.v2 2 0 - 0 0 0 - - - 0s 0951_seek_test",
	}
	for _, l := range lines[2:5] {
		f := strings.Fields(l)
		if got := strings.Join(f, " "); got != want[f[1]] {
			t.Errorf("partition %s:\n got %s\nwant %s", f[1], got, want[f[1]])
		}
	}
	if !strings.Contains(out, "total lag 3; 1 of 3 partition(s) behind\n") || !strings.HasSuffix(out, "(no database: sink_offsets not read)\n") {
		t.Errorf("footer:\n%s", out)
	}

	code, out, _ = scRun(t, "groups", "report", "orders-sink", "--json")
	var views []groupView
	if code != 0 || json.Unmarshal([]byte(out), &views) != nil || len(views) != 1 || len(views[0].Parts) != 3 {
		t.Fatalf("json: exit %d\n%s", code, out)
	}
	p0 := views[0].Parts[0]
	if p0.Committed != 2 || p0.End != 5 || p0.Sink != -1 || p0.Lag() != 3 || p0.LastConsumed == nil || !p0.LastConsumed.Equal(base.Add(time.Minute)) {
		t.Errorf("partition 0 as JSON: %+v", p0)
	}
}

// A group that has never committed starts at the log start: all of its service's topics are lag.
func TestGroupsReportOfAGroupWithoutOffsets(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"payments.v1": 2})
	e.ProduceN(t, "payments.v1", 1, 2, func(i int) ([]byte, []byte) { return []byte("O-41002"), []byte("p") })
	code, out, _ := scRun(t, "groups", "report", "payments-sink")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	if !strings.HasPrefix(out, "group payments-sink (sy-payments): Dead, 0 member(s)\n") || !strings.Contains(out, "total lag 2; 1 of 2 partition(s) behind\n") {
		t.Errorf("output:\n%s", out)
	}
	if f := xRow(out, "payments.v1"); f == nil || f[2] != "-" {
		t.Errorf("no committed offset: %v", f)
	}
}

func TestLag(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 3})
	base := time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)
	xOrders(t, e, base)
	code, out, _ := scRun(t, "lag", "orders-sink")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	if f := xRow(out, "sy-orders"); strings.Join(f, " ") != "sy-orders orders-sink Empty 0 3 1/3 2026-06-09T12:02:00Z 2m00s" {
		t.Errorf("row %v\n%s", f, out)
	}
	if !strings.Contains(out, "total lag 3\n") {
		t.Errorf("total:\n%s", out)
	}

	t0 := time.Now()
	code, out, errOut := scRun(t, "lag", "orders-sink", "--wait", "1s")
	if code != 1 || errOut != "lag: still behind after 1s: orders-sink (3)\n" || !strings.Contains(out, "total lag 3\n") {
		t.Errorf("--wait while behind: exit %d %q\n%s", code, errOut, out)
	}
	if took := time.Since(t0); took > 10*time.Second {
		t.Errorf("--wait 1s took %s", took)
	}
	if code, out, _ = scRun(t, "lag", "orders-sink", "--wait", "1s", "--max", "3"); code != 0 || !strings.HasSuffix(out, "lag: caught up (at most 3 behind)\n") {
		t.Errorf("--max 3: exit %d\n%s", code, out)
	}
	e.Seed(t, "orders-sink", "orders.v2", map[int32]int64{0: 5}, "")
	if code, out, _ = scRun(t, "lag", "orders-sink", "--wait", "5s"); code != 0 || !strings.Contains(out, "lag: caught up (at most 0 behind)\n") {
		t.Errorf("caught up: exit %d\n%s", code, out)
	}
}

func TestLagWatch(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 3})
	xOrders(t, e, time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC))
	code, out, _ := scRun(t, "lag", "orders-sink", "--watch", "300ms")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	if f := xRow(out, "orders-sink"); strings.Join(f, " ") != "orders-sink 3 3 0.0 0.0 never orders.v2/0" {
		t.Errorf("row %v\n%s", f, out)
	}
	for _, args := range [][]string{{"lag", "--watch", "1s", "--wait", "1s"}, {"lag", "--wait", "-1s"}} {
		if code, _, _ := scRun(t, args...); code != 2 {
			t.Errorf("%v: exit %d, want 2", args, code)
		}
	}
}

func TestDLQStats(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 6})
	scLetters(t, e)
	code, out, errOut := scRun(t, "dlq", "stats", scGroup)
	if code != 0 {
		t.Fatalf("exit %d: %s", code, errOut)
	}
	lines := scLines(out)
	if !strings.HasPrefix(lines[0], "dlq.orders-sink: 6 letter(s) (envelope v2 4, envelope v1 1), dead from ") {
		t.Errorf("summary %q", lines[0])
	}
	for _, want := range []string{
		"  1 record(s) without envelope headers (not letters; inspect-dlq shows them)\n",
		"  reason    invalid 3, late 1, undecodable 1\n",
		"  origin    orders.v2/1 2, orders.v2/3 1, orders.v2/4 1, orders.v2/5 1\n",
		"  consumer  sy-orders 5\n",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("output lacks %q:\n%s", want, out)
		}
	}
	code, out, _ = scRun(t, "dlq", "stats", scGroup, "--by", "error")
	if code != 0 {
		t.Fatalf("--by error: exit %d", code)
	}
	if f := xRow(out, "ERROR"); strings.Join(f, " ") != "ERROR LETTERS FIRST DEAD LAST DEAD" {
		t.Errorf("header %v", f)
	}
	if !strings.Contains(out, "  invalid order: unknown store \"…\" ") || !strings.Contains(out, "  decode (writer schema id N): body: short buffer ") {
		t.Errorf("error shapes:\n%s", out)
	}
	code, out, _ = scRun(t, "dlq", "stats", "payments-sink", "refunds-sink")
	if code != 0 || out != "dlq.payments-sink: no such topic\n\ndlq.refunds-sink: no such topic\n" {
		t.Errorf("groups without letters: exit %d\n%s", code, out)
	}
	if code, _, errOut := scRun(t, "dlq", "stats", "--by", "store"); code != 2 || !strings.Contains(errOut, "--by takes reason, origin, consumer, day, error or range") {
		t.Errorf("--by store: %d %q", code, errOut)
	}
	code, out, _ = scRun(t, "dlq", "stats", scGroup, "--by", "range")
	if code != 0 || !strings.Contains(out, "\n  orders.v2/") {
		t.Errorf("--by range: exit %d\n%s", code, out)
	}
	// redrive is untouched by the added subcommand.
	if code, _, errOut := scRun(t, "dlq", "replay", scGroup); code != 2 || !strings.Contains(errOut, "usage: streamctl dlq redrive GROUP") {
		t.Errorf("dlq replay: %d %q", code, errOut)
	}
}

func TestFinanceStatusUsage(t *testing.T) {
	for _, tc := range []struct {
		args []string
		want string
	}{
		{[]string{"finance-status", "export"}, "streamctl finance-status: usage: streamctl finance-status [--day D | --from D --to D]"},
		{[]string{"finance-status", "--day", "2026-06-09", "--from", "2026-06-01"}, "streamctl finance-status: give --day or --from/--to, not both"},
		{[]string{"finance-status", "--from", "2026-06-09", "--to", "2026-06-01"}, "streamctl finance-status: --to is before --from"},
		{[]string{"finance-status", "--day", "9 June"}, "streamctl finance-status: "},
	} {
		code, _, errOut := scRun(t, tc.args...)
		if code != 2 || !strings.HasPrefix(errOut, tc.want) {
			t.Errorf("%v: exit %d %q", tc.args, code, errOut)
		}
	}
}
