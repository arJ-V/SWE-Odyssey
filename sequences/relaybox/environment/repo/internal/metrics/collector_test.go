package metrics

import (
	"strings"
	"testing"
	"time"
)

func TestWriteTextGroupsAndEscapes(t *testing.T) {
	var b strings.Builder
	WriteText(&b, Snapshot{At: time.Unix(0, 0), Gauges: []Sample{
		{Name: "relay_deliveries", Help: "Deliveries by state.", Labels: map[string]string{"state": "pending"}, Value: 3},
		{Name: "relay_breakers", Help: "Breakers.", Labels: map[string]string{"state": "open"}, Value: 1},
		{Name: "relay_deliveries", Help: "Deliveries by state.", Labels: map[string]string{"state": "dead"}, Value: 2},
		{Name: "relay_singleton_held", Help: "Held.", Labels: map[string]string{"name": "meter", "holder": `a"b`}, Value: 1},
	}})
	out := b.String()
	if strings.Count(out, "# TYPE relay_deliveries gauge") != 1 {
		t.Fatalf("one header per metric:\n%s", out)
	}
	if strings.Index(out, "relay_breakers") > strings.Index(out, "relay_deliveries") {
		t.Fatalf("metrics sorted by name:\n%s", out)
	}
	if !strings.Contains(out, `relay_singleton_held{holder="a\"b",name="meter"} 1`) {
		t.Fatalf("labels sorted and escaped:\n%s", out)
	}
}

func TestQueriesNameTheirLabels(t *testing.T) {
	for _, q := range queries {
		if !strings.HasPrefix(q.name, "relay_") || q.help == "" {
			t.Errorf("%s: name or help", q.name)
		}
		if strings.Contains(q.sql, "now()") || strings.Contains(strings.ToLower(q.sql), "current_timestamp") {
			t.Errorf("%s: uses the database clock (ADR 0007)", q.name)
		}
	}
}
