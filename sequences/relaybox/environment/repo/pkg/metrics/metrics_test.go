package metrics

import (
	"strings"
	"testing"
)

func TestRegistryWritesPrometheusText(t *testing.T) {
	r := NewRegistry()
	c := r.Counter("relay_claims_total", "Deliveries claimed.")
	c.Add(3)
	c.Inc()
	r.Gauge("relay_in_flight", "Deliveries in flight.").Set(2.5)
	if again := r.Counter("relay_claims_total", "ignored"); again != c {
		t.Fatal("registering a name twice returned a new counter")
	}
	var b strings.Builder
	r.WriteText(&b)
	want := "# HELP relay_claims_total Deliveries claimed.\n# TYPE relay_claims_total counter\nrelay_claims_total 4\n" +
		"# HELP relay_in_flight Deliveries in flight.\n# TYPE relay_in_flight gauge\nrelay_in_flight 2.5\n"
	if b.String() != want {
		t.Fatalf("got\n%s\nwant\n%s", b.String(), want)
	}
}

func TestInvalidNamePanics(t *testing.T) {
	defer func() {
		if recover() == nil {
			t.Fatal("no panic for an invalid name")
		}
	}()
	NewRegistry().Counter("9lives", "")
}
