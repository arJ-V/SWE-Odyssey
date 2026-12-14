package streamctl

// topics, groups and schemas: the read-only views of the cluster and the registry that the
// runbooks start from (consumer lag, partition stall, schema change). Their columns are what
// people and scripts read.

import (
	"strings"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume/consumetest"
)

func scFields(line string) []string { return strings.Fields(line) }

func TestTopicsList(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 3, "payments.v1": 2})
	e.ProduceN(t, "orders.v2", 0, 4, consumetest.Values("o"))
	e.ProduceN(t, "orders.v2", 2, 1, consumetest.Values("o"))
	e.ProduceN(t, "payments.v1", 1, 2, consumetest.Values("p"))
	code, out, _ := scRun(t, "topics", "list")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	rows := map[string][]string{}
	lines := scLines(out)
	if strings.Join(scFields(lines[0]), " ") != "TOPIC PARTITIONS RECORDS" {
		t.Fatalf("header %q", lines[0])
	}
	var order []string
	for _, l := range lines[1:] {
		f := scFields(l)
		rows[f[0]] = f
		order = append(order, f[0])
	}
	if strings.Join(rows["orders.v2"], " ") != "orders.v2 3 5" || strings.Join(rows["payments.v1"], " ") != "payments.v1 2 2" {
		t.Fatalf("rows %v", rows)
	}
	for i := 1; i < len(order); i++ {
		if order[i-1] > order[i] {
			t.Fatalf("not sorted: %v", order)
		}
	}
}

func TestTopicsDescribe(t *testing.T) {
	e := newSCEnv(t, nil)
	e.CreateTopic(t, "refunds.v1", 3, map[string]string{"retention.ms": "-1", "segment.ms": "2592000000"})
	e.ProduceN(t, "refunds.v1", 1, 3, consumetest.Values("r"))
	e.DeleteRecordsBefore(t, "refunds.v1", 1, 1)
	code, out, _ := scRun(t, "topics", "describe", "refunds.v1")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	for _, want := range []string{"topic refunds.v1\n", "configs (set on the topic):\n", "  retention.ms = -1\n", "  segment.ms = 2592000000\n"} {
		if !strings.Contains(out, want) {
			t.Errorf("output lacks %q:\n%s", want, out)
		}
	}
	lines := scLines(out[strings.Index(out, "PARTITION"):])
	if len(lines) != 4 || strings.Join(scFields(lines[0]), " ") != "PARTITION START END" {
		t.Fatalf("partition table:\n%s", out)
	}
	if strings.Join(scFields(lines[2]), " ") != "1 1 3" {
		t.Errorf("partition 1: %q, want its log start 1 and end 3", lines[2])
	}
	code, _, errOut := scRun(t, "topics", "describe")
	if code != 2 || !strings.Contains(errOut, "usage: streamctl topics describe TOPIC") {
		t.Errorf("without a topic: %d %q", code, errOut)
	}
}

func TestTopicsDescribeInASandbox(t *testing.T) {
	e := newSCEnv(t, nil)
	e.CreateTopic(t, "sbx1.orders.v2", 6, nil)
	t.Setenv("SY_NAMESPACE", "sbx1")
	code, out, _ := scRun(t, "topics", "describe", "orders.v2")
	if code != 0 || !strings.HasPrefix(out, "topic sbx1.orders.v2\n") || strings.Count(out, "\n") != 9 {
		t.Fatalf("exit %d:\n%s", code, out)
	}
}

// groups describe is what the partition-stall runbook reads: per partition the committed offset,
// the end, the lag, and (describe, not lag) the broker time of the last record consumed and the
// offset's metadata (a seek step's name).
func TestGroupsDescribeAndLag(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 3})
	at := time.Date(2026, 6, 9, 12, 0, 0, 0, time.UTC)
	cl := e.Client(t, kgo.RecordPartitioner(kgo.ManualPartitioner()))
	for p, n := range []int{5, 3, 0} {
		for i := 0; i < n; i++ {
			r := &kgo.Record{Topic: "orders.v2", Partition: int32(p), Value: []byte("x"), Timestamp: at.Add(time.Duration(p*10+i) * time.Minute)}
			if err := cl.ProduceSync(t.Context(), r).FirstErr(); err != nil {
				t.Fatal(err)
			}
		}
	}
	e.Seed(t, "orders-sink", "orders.v2", map[int32]int64{0: 2, 1: 3, 2: 0}, "0947_seek_test")
	code, out, _ := scRun(t, "groups", "lag", "orders-sink")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	lines := scLines(out)
	var table []string
	for _, l := range lines {
		if strings.HasPrefix(l, "group ") || strings.HasPrefix(l, "  member ") {
			continue
		}
		table = append(table, strings.Join(scFields(l), " "))
	}
	want := []string{"TOPIC PARTITION COMMITTED END LAG", "orders.v2 0 2 5 3", "orders.v2 1 3 3 0", "orders.v2 2 0 0 0", "total lag 3"}
	if strings.Join(table, "\n") != strings.Join(want, "\n") {
		t.Fatalf("groups lag:\n%s", out)
	}
	code, out, _ = scRun(t, "groups", "describe", "orders-sink")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	if !strings.Contains(out, "LAST CONSUMED (broker time)  METADATA") {
		t.Fatalf("describe header:\n%s", out)
	}
	for _, l := range scLines(out) {
		f := scFields(l)
		if len(f) > 0 && f[0] == "orders.v2" && f[1] == "0" {
			if f[5] != "2026-06-09T12:01:00Z" || f[6] != "0947_seek_test" {
				t.Errorf("partition 0: %q, want the broker time of offset 1 and the seek's metadata", l)
			}
		}
		if len(f) > 0 && f[0] == "orders.v2" && f[1] == "2" && f[5] != "-" {
			t.Errorf("partition 2 has consumed nothing: %q", l)
		}
	}
}

func TestGroupsDescribeOfAGroupWithoutOffsets(t *testing.T) {
	newSCEnv(t, nil)
	code, out, _ := scRun(t, "groups", "describe", "preview-sink")
	if code != 0 || !strings.HasSuffix(out, "no committed offsets\n") {
		t.Fatalf("exit %d: %q", code, out)
	}
}

func TestGroupsList(t *testing.T) {
	e := newSCEnv(t, map[string]int32{"orders.v2": 2, "payments.v1": 1, "sbx1.orders.v2": 2})
	e.ProduceN(t, "orders.v2", 0, 4, consumetest.Values("o"))
	e.ProduceN(t, "payments.v1", 0, 2, consumetest.Values("p"))
	e.Seed(t, "orders-sink", "orders.v2", map[int32]int64{0: 1, 1: 0}, "")
	e.Seed(t, "payments-sink", "payments.v1", map[int32]int64{0: 2}, "")
	e.Seed(t, "sbx1.orders-sink", "sbx1.orders.v2", map[int32]int64{0: 0}, "")
	code, out, _ := scRun(t, "groups", "list")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	lines := scLines(out)
	if strings.Join(scFields(lines[0]), " ") != "GROUP STATE MEMBERS TOPICS (LAG)" || len(lines) != 3 {
		t.Fatalf("groups list (a sandbox's groups are not listed outside it):\n%s", out)
	}
	if f := scFields(lines[1]); f[0] != "orders-sink" || f[2] != "0" || strings.Join(f[3:], " ") != "orders.v2 (3)" {
		t.Errorf("orders-sink: %q", lines[1])
	}
	_, out, _ = scRun(t, "groups", "list", "--topic", "payments.v1")
	if lines := scLines(out); len(lines) != 2 || !strings.HasPrefix(lines[1], "payments-sink") {
		t.Fatalf("--topic payments.v1:\n%s", out)
	}
	t.Setenv("SY_NAMESPACE", "sbx1")
	_, out, _ = scRun(t, "groups", "list")
	if lines := scLines(out); len(lines) != 2 || !strings.HasPrefix(lines[1], "orders-sink ") || !strings.Contains(lines[1], "orders.v2 (0)") {
		t.Fatalf("in sbx1:\n%s", out)
	}
}

func scSchemasEnv(t *testing.T) *scEnv {
	e := newSCEnv(t, nil)
	for v := 1; v <= 4; v++ {
		e.reg.registerFile(t, "orders.v2-value", v, 500+v)
	}
	e.reg.registerFile(t, "payments.v1-value", 1, 511)
	e.reg.levels["orders.v2-value"] = "FULL"
	return e
}

func TestSchemasList(t *testing.T) {
	scSchemasEnv(t)
	code, out, _ := scRun(t, "schemas", "list")
	lines := scLines(out)
	if code != 0 || len(lines) != 3 {
		t.Fatalf("exit %d:\n%s", code, out)
	}
	if strings.Join(scFields(lines[0]), " ") != "SUBJECT VERSIONS COMPAT IDS" ||
		strings.Join(scFields(lines[1]), " ") != "orders.v2-value 4 FULL 501,502,503,504" ||
		strings.Join(scFields(lines[2]), " ") != "payments.v1-value 1 BACKWARD 511" {
		t.Fatalf("schemas list:\n%s", out)
	}
}

func TestSchemasShow(t *testing.T) {
	scSchemasEnv(t)
	code, out, _ := scRun(t, "schemas", "show", "orders.v2-value")
	if code != 0 || !strings.HasPrefix(out, "subject orders.v2-value, compatibility FULL, versions [1 2 3 4]\n") {
		t.Fatalf("exit %d:\n%s", code, out)
	}
	if strings.Count(out, "--- version") != 1 || !strings.Contains(out, "--- version 4 (id 504)\n{\n") {
		t.Fatalf("without --versions only the latest is shown:\n%s", out)
	}
	_, out, _ = scRun(t, "schemas", "show", "orders.v2-value", "--versions")
	if strings.Count(out, "--- version") != 4 || !strings.Contains(out, "--- version 1 (id 501)") {
		t.Fatalf("--versions:\n%s", out)
	}
	code, _, errOut := scRun(t, "schemas", "show", "orders.v3-value")
	if code != 1 || !strings.Contains(errOut, "Subject 'orders.v3-value' not found.") {
		t.Fatalf("an unknown subject: %d %q", code, errOut)
	}
}

func TestSchemasID(t *testing.T) {
	e := scSchemasEnv(t)
	e.reg.register("sbx1.orders.v2-value", 502, e.reg.schemas[502]) // ids are global: a sandbox subject names the same id
	code, out, _ := scRun(t, "schemas", "id", "502")
	lines := scLines(out)
	if code != 0 || lines[0] != "id 502 is orders.v2-value version 2" || lines[1] != "id 502 is sbx1.orders.v2-value version 1" || lines[2] != "{" {
		t.Fatalf("exit %d:\n%s", code, out)
	}
	code, _, errOut := scRun(t, "schemas", "id", "x302")
	if code != 2 || !strings.Contains(errOut, "schema ids are numbers") {
		t.Fatalf("%d %q", code, errOut)
	}
}
