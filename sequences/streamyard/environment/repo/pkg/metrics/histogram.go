package metrics

// Histograms: a distribution per series (how long a handler took, how big a batch was), kept as
// cumulative bucket counts, a sum and a count, as Prometheus reads them. Like counters they are
// process-wide and never reset; a histogram is made once (usually in a package variable) and
// observed from any goroutine.
//
//	var batchSeconds = metrics.NewHistogram("sink_batch_seconds", "Time to land one batch.", metrics.DefBuckets)
//	...
//	start := time.Now()
//	err := land(ctx, batch)
//	batchSeconds.ObserveSince(topic, start)

import (
	"fmt"
	"math"
	"sort"
	"sync"
	"time"
)

// DefBuckets are latency buckets in seconds, from 5 ms to 10 s.
var DefBuckets = []float64{0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10}

// histograms are the process's histograms, by name without prefix (under mu).
var histograms = map[string]*Hist{}

// Hist is a histogram: one distribution per key.
type Hist struct {
	name    string
	help    string
	buckets []float64 // upper bounds, ascending, without +Inf

	mu     sync.Mutex
	series map[string]*histSeries
}

type histSeries struct {
	counts []uint64 // per bucket, not cumulative; the last is +Inf
	sum    float64
	count  uint64
}

// NewHistogram returns the process's histogram of that name, making it on first use. Asking again
// for a name with other buckets is a programming error and panics.
func NewHistogram(name, help string, buckets []float64) *Hist {
	b := append([]float64(nil), buckets...)
	if len(b) == 0 {
		b = append(b, DefBuckets...)
	}
	for i := range b {
		if math.IsNaN(b[i]) || math.IsInf(b[i], 0) {
			panic(fmt.Sprintf("metrics: histogram %s: bucket bound %v", name, b[i]))
		}
		if i > 0 && b[i] <= b[i-1] {
			panic(fmt.Sprintf("metrics: histogram %s: buckets must ascend (%v after %v)", name, b[i], b[i-1]))
		}
	}
	mu.Lock()
	defer mu.Unlock()
	if h, ok := histograms[name]; ok {
		if !sameBounds(h.buckets, b) {
			panic(fmt.Sprintf("metrics: histogram %s already exists with buckets %v", name, h.buckets))
		}
		return h
	}
	h := &Hist{name: name, help: help, buckets: b, series: map[string]*histSeries{}}
	histograms[name] = h
	return h
}

func sameBounds(a, b []float64) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if a[i] != b[i] {
			return false
		}
	}
	return true
}

// Name is the histogram's name without prefix.
func (h *Hist) Name() string { return h.name }

// Buckets are the histogram's upper bounds (without +Inf).
func (h *Hist) Buckets() []float64 { return append([]float64(nil), h.buckets...) }

// Observe adds one value to a key's distribution. NaN is ignored.
func (h *Hist) Observe(key string, v float64) {
	if math.IsNaN(v) {
		return
	}
	i := sort.SearchFloat64s(h.buckets, v) // first bound >= v; len(buckets) is +Inf
	h.mu.Lock()
	defer h.mu.Unlock()
	s := h.series[key]
	if s == nil {
		s = &histSeries{counts: make([]uint64, len(h.buckets)+1)}
		h.series[key] = s
	}
	s.counts[i]++
	s.sum += v
	s.count++
}

// ObserveSince observes the seconds since start.
func (h *Hist) ObserveSince(key string, start time.Time) {
	h.Observe(key, time.Since(start).Seconds())
}

// Bucket is one cumulative bucket: the number of observations at or below UpperBound.
type Bucket struct {
	UpperBound float64
	Count      uint64
}

// Distribution is one key's histogram at a moment.
type Distribution struct {
	Buckets []Bucket // cumulative, ascending, the last at +Inf
	Sum     float64
	Count   uint64
}

// Snapshot returns every key's distribution.
func (h *Hist) Snapshot() map[string]Distribution {
	h.mu.Lock()
	defer h.mu.Unlock()
	out := make(map[string]Distribution, len(h.series))
	for key, s := range h.series {
		d := Distribution{Sum: s.sum, Count: s.count, Buckets: make([]Bucket, len(s.counts))}
		var cum uint64
		for i, c := range s.counts {
			cum += c
			bound := math.Inf(1)
			if i < len(h.buckets) {
				bound = h.buckets[i]
			}
			d.Buckets[i] = Bucket{UpperBound: bound, Count: cum}
		}
		out[key] = d
	}
	return out
}

// family is the histogram as a family of the text format.
func (h *Hist) family() Family {
	f := Family{Name: Prefix + h.name, Help: h.help, Type: Histogram}
	snap := h.Snapshot()
	keys := make([]string, 0, len(snap))
	for k := range snap {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		d := snap[k]
		for _, b := range d.Buckets {
			f.Samples = append(f.Samples, Sample{Name: f.Name + "_bucket",
				Labels: []Label{{"key", k}, {"le", FormatValue(b.UpperBound)}}, Value: float64(b.Count)})
		}
		f.Samples = append(f.Samples,
			Sample{Name: f.Name + "_sum", Labels: []Label{{"key", k}}, Value: d.Sum},
			Sample{Name: f.Name + "_count", Labels: []Label{{"key", k}}, Value: float64(d.Count)})
	}
	return f
}
