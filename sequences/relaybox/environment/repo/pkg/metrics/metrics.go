// Package metrics is the process side of relaybox's metrics: counters and gauges registered by
// name, written in the Prometheus text format on GET /metrics. Every process serves its own on
// RELAY_METRICS_ADDR when that is set (none when it is not); deploy/alerts.yaml and `relayctl top`
// read them.
package metrics

import (
	"context"
	"fmt"
	"io"
	"log"
	"math"
	"net"
	"net/http"
	"os"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// Default is the process's registry.
var Default = NewRegistry()

// Registry holds a process's metrics.
type Registry struct {
	mu      sync.Mutex
	metrics map[string]metric
}

type metric interface {
	write(w io.Writer, name string)
	help() string
	kind() string
}

// NewRegistry returns an empty registry.
func NewRegistry() *Registry { return &Registry{metrics: map[string]metric{}} }

// Counter only goes up.
type Counter struct {
	text string
	v    atomic.Uint64
}

// Add adds n.
func (c *Counter) Add(n uint64) { c.v.Add(n) }

// Inc adds one.
func (c *Counter) Inc() { c.v.Add(1) }

// Value is the count so far.
func (c *Counter) Value() uint64 { return c.v.Load() }

func (c *Counter) write(w io.Writer, name string) { fmt.Fprintf(w, "%s %d\n", name, c.v.Load()) }
func (c *Counter) help() string                   { return c.text }
func (c *Counter) kind() string                   { return "counter" }

// Gauge is a value that goes up and down.
type Gauge struct {
	text string
	bits atomic.Uint64
}

// Set sets the value.
func (g *Gauge) Set(v float64) { g.bits.Store(math.Float64bits(v)) }

// Value is the current value.
func (g *Gauge) Value() float64 { return math.Float64frombits(g.bits.Load()) }

func (g *Gauge) write(w io.Writer, name string) { fmt.Fprintf(w, "%s %g\n", name, g.Value()) }
func (g *Gauge) help() string                   { return g.text }
func (g *Gauge) kind() string                   { return "gauge" }

// Counter registers (or returns the registered) counter called name.
func (r *Registry) Counter(name, help string) *Counter {
	return register(r, name, func() metric { return &Counter{text: help} }).(*Counter)
}

// Gauge registers (or returns the registered) gauge called name.
func (r *Registry) Gauge(name, help string) *Gauge {
	return register(r, name, func() metric { return &Gauge{text: help} }).(*Gauge)
}

func register(r *Registry, name string, make func() metric) metric {
	if !validName(name) {
		panic(fmt.Sprintf("metrics: invalid name %q", name))
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	if m, ok := r.metrics[name]; ok {
		return m
	}
	m := make()
	r.metrics[name] = m
	return m
}

func validName(name string) bool {
	if name == "" {
		return false
	}
	for i, c := range name {
		if !(c == '_' || c == ':' || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (i > 0 && c >= '0' && c <= '9')) {
			return false
		}
	}
	return true
}

// WriteText writes every metric in the Prometheus text format, sorted by name.
func (r *Registry) WriteText(w io.Writer) {
	r.mu.Lock()
	names := make([]string, 0, len(r.metrics))
	for name := range r.metrics {
		names = append(names, name)
	}
	ms := make(map[string]metric, len(r.metrics))
	for k, v := range r.metrics {
		ms[k] = v
	}
	r.mu.Unlock()
	sort.Strings(names)
	for _, name := range names {
		m := ms[name]
		fmt.Fprintf(w, "# HELP %s %s\n# TYPE %s %s\n", name, strings.ReplaceAll(m.help(), "\n", " "), name, m.kind())
		m.write(w, name)
	}
}

// Handler serves the registry on GET.
func (r *Registry) Handler() http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if req.Method != http.MethodGet {
			http.Error(w, "GET only", http.StatusMethodNotAllowed)
			return
		}
		w.Header().Set("Content-Type", "text/plain; version=0.0.4")
		r.WriteText(w)
	})
}

// ServeFromEnv serves Default on RELAY_METRICS_ADDR until ctx ends; without that variable it does
// nothing. A process calls it once, before its main loop.
func ServeFromEnv(ctx context.Context, process string) {
	addr := os.Getenv("RELAY_METRICS_ADDR")
	if addr == "" {
		return
	}
	lis, err := net.Listen("tcp", addr)
	if err != nil {
		log.Printf("%s: metrics on %s: %v (not served)", process, addr, err)
		return
	}
	mux := http.NewServeMux()
	mux.Handle("/metrics", Default.Handler())
	srv := &http.Server{Handler: mux, ReadHeaderTimeout: 5 * time.Second}
	go func() {
		<-ctx.Done()
		shut, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()
		_ = srv.Shutdown(shut)
	}()
	go func() {
		if err := srv.Serve(lis); err != nil && err != http.ErrServerClosed {
			log.Printf("%s: metrics: %v", process, err)
		}
	}()
}
