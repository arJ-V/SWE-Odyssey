package metrics_test

import (
	"testing"

	"streamyard/pkg/metrics"
)

// Counters and gauges are process-wide and never reset, so each test uses names of its own and
// checks what it added (the tests also pass with -count=N).

func value(name, label string) float64 { return metrics.Snapshot()[name][label] }

func TestCountersAddAndGaugesSet(t *testing.T) {
	before := value("test_records_total", "orders.v2")
	beforeP := value("test_records_total", "payments.v1")
	metrics.Inc("test_records_total", "orders.v2")
	metrics.Inc("test_records_total", "orders.v2")
	metrics.Add("test_records_total", "payments.v1", 40)
	metrics.Set("test_lag", "orders-sink 3", 12)
	metrics.Set("test_lag", "orders-sink 3", 7)
	if got := value("test_records_total", "orders.v2") - before; got != 2 {
		t.Errorf("two Inc added %v", got)
	}
	if got := value("test_records_total", "payments.v1") - beforeP; got != 40 {
		t.Errorf("Add(40) added %v", got)
	}
	if got := value("test_lag", "orders-sink 3"); got != 7 {
		t.Errorf("a gauge keeps the last value set, got %v", got)
	}
}

func TestSnapshotIsACopy(t *testing.T) {
	metrics.Inc("test_copy_total", "x")
	snap := metrics.Snapshot()
	was := snap["test_copy_total"]["x"]
	snap["test_copy_total"]["x"] = -1
	if value("test_copy_total", "x") != was {
		t.Error("changing a snapshot changed the counter")
	}
}

func TestServeWithoutAnAddressDoesNothing(t *testing.T) {
	t.Setenv("SY_METRICS_ADDR", "")
	metrics.Serve()
}
