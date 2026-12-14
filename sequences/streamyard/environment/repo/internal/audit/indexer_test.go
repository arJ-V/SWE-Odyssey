package audit_test

// What sy-audit indexes, checked without a database: the topics it reads are exactly the
// registered dead-letter topics, and a record that is not a letter is skipped before anything is
// written. The indexing itself is in indexer_integration_test.go.

import (
	"context"
	"testing"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/internal/audit"
	"streamyard/pkg/dlq"
	"streamyard/pkg/topics"
)

const repoRoot = "../.."

func TestARecordWithoutAnEnvelopeIsSkipped(t *testing.T) {
	ix := &audit.Indexer{} // no pool: a write would panic
	for _, rec := range []*kgo.Record{
		{Topic: "dlq.orders-sink", Value: []byte("hand-produced test record")},
		{Topic: "dlq.orders-sink", Headers: []kgo.RecordHeader{{Key: "sy-redriven-from", Value: []byte("dlq.orders-sink/0@3")}}},
		{Topic: "dlq.orders-sink", Value: nil},
	} {
		if err := ix.Handle(context.Background(), rec); err != nil {
			t.Errorf("%+v: %v", rec.Headers, err)
		}
	}
}

// sy-audit's topics come from deploy/dlq.yaml (topics_from in deploy/services.yaml), not from a
// list of its own: a group registered there is indexed without touching sy-audit.
func TestSyAuditReadsTheRegisteredDeadLetterTopics(t *testing.T) {
	svcs, err := topics.LoadServices(repoRoot)
	if err != nil {
		t.Fatal(err)
	}
	svc, ok := svcs.Lookup("sy-audit")
	if !ok {
		t.Fatal("no sy-audit in deploy/services.yaml")
	}
	if svc.TopicsFrom != dlq.RegistryPath || len(svc.Topics) != 0 {
		t.Fatalf("sy-audit's topics: %v from %q, want them from %s only", svc.Topics, svc.TopicsFrom, dlq.RegistryPath)
	}
	if svc.DLQ {
		t.Fatal("sy-audit must not dead-letter: a letter about a letter would be indexed by sy-audit itself")
	}
	reg, err := dlq.LoadRegistry(repoRoot)
	if err != nil {
		t.Fatal(err)
	}
	names := reg.TopicNames()
	if len(names) == 0 {
		t.Fatal("deploy/dlq.yaml lists no topics")
	}
	for _, n := range names {
		if !topics.IsDLQ(n) {
			t.Errorf("%s is not a dead-letter topic name", n)
		}
		if g := topics.GroupOfDLQ(n); !reg.Has(g) {
			t.Errorf("%s: group %s not registered", n, g)
		}
	}
	for _, g := range svcs.Groups() {
		if g == svc.Group && reg.Has(g) {
			t.Errorf("sy-audit's own group %s is registered as dead-lettering", g)
		}
	}
}
