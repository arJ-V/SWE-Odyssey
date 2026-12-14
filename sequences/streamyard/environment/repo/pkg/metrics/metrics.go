// Package metrics keeps the process's counters and serves them in the Prometheus text format on
// SY_METRICS_ADDR (ADR 0013). Alerts in deploy/alerts.yaml are written against these names.
package metrics

import (
	"net/http"
	"os"
	"sync"
)

var (
	mu       sync.Mutex
	counters = map[string]map[string]float64{} // name -> label value -> count
	gauges   = map[string]map[string]float64{}
)

// Inc adds one to a counter with one label value.
func Inc(name, label string) { Add(name, label, 1) }

// Add adds v to a counter.
func Add(name, label string, v float64) {
	mu.Lock()
	defer mu.Unlock()
	m := counters[name]
	if m == nil {
		m = map[string]float64{}
		counters[name] = m
	}
	m[label] += v
}

// Set sets a gauge.
func Set(name, label string, v float64) {
	mu.Lock()
	defer mu.Unlock()
	m := gauges[name]
	if m == nil {
		m = map[string]float64{}
		gauges[name] = m
	}
	m[label] = v
}

// Snapshot returns a copy of every counter and gauge.
func Snapshot() map[string]map[string]float64 {
	mu.Lock()
	defer mu.Unlock()
	out := map[string]map[string]float64{}
	for _, src := range []map[string]map[string]float64{counters, gauges} {
		for n, m := range src {
			c := map[string]float64{}
			for k, v := range m {
				c[k] = v
			}
			out[n] = c
		}
	}
	return out
}

// Serve starts the metrics endpoint when SY_METRICS_ADDR is set.
func Serve() {
	addr := os.Getenv("SY_METRICS_ADDR")
	if addr == "" {
		return
	}
	mux := http.NewServeMux()
	mux.Handle("/metrics", TextHandler())
	go func() { _ = http.ListenAndServe(addr, mux) }()
}
