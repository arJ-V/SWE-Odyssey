package metrics

// The Prometheus text exposition format (version 0.0.4), written in full: a HELP and a TYPE line
// per family, label values escaped as the format says, and histograms as their _bucket, _sum and
// _count series. TextHandler is the endpoint every process serves (Serve, metrics.go); ParseText
// reads a scrape back, and alerts.go evaluates deploy/alerts.yaml against two of them (`streamctl
// alerts`).
//
// Names are stored without the sy_ prefix, as Inc, Add and Set take them; the exposition adds it.

import (
	"bufio"
	"fmt"
	"io"
	"math"
	"net/http"
	"sort"
	"strconv"
	"strings"
)

// Prefix is put before every name the process exposes.
const Prefix = "sy_"

// Type is a metric family's type.
type Type string

// The family types of the text format.
const (
	Counter   Type = "counter"
	Gauge     Type = "gauge"
	Histogram Type = "histogram"
	Untyped   Type = "untyped"
)

// Label is one label of a sample.
type Label struct {
	Name  string
	Value string
}

// Sample is one line of a scrape: a series name (for a histogram, the family's name with _bucket,
// _sum or _count), its labels and its value.
type Sample struct {
	Name   string
	Labels []Label
	Value  float64
}

// Label returns the value of a label, or "".
func (s Sample) Label(name string) string {
	for _, l := range s.Labels {
		if l.Name == name {
			return l.Value
		}
	}
	return ""
}

// Series is the sample's identity: its name and labels in a canonical order.
func (s Sample) Series() string {
	ls := append([]Label(nil), s.Labels...)
	sort.Slice(ls, func(i, j int) bool { return ls[i].Name < ls[j].Name })
	var b strings.Builder
	b.WriteString(s.Name)
	writeLabels(&b, ls)
	return b.String()
}

// Family is a metric family: its samples share a name (or, for a histogram, a base name).
type Family struct {
	Name    string
	Help    string
	Type    Type
	Samples []Sample
}

type description struct {
	typ  Type
	help string
}

// descriptions are the help texts registered with Describe, by name without prefix.
var descriptions = map[string]description{}

// Describe gives a counter or gauge a help text in the exposition. Histograms carry theirs.
func Describe(name string, typ Type, help string) {
	mu.Lock()
	defer mu.Unlock()
	descriptions[name] = description{typ: typ, help: help}
}

func init() {
	// The runner's counters (pkg/consume), named in deploy/alerts.yaml.
	Describe("consume_records_total", Counter, "Records a consumer finished (landed or dead-lettered), by topic.")
	Describe("consume_retries_total", Counter, "Retries of a handler that failed with a transient error, by topic.")
	Describe("consume_errors_total", Counter, "Handler errors that were not dead-lettered, by topic.")
	Describe("consume_dead_letters_total", Counter, "Records dead-lettered, by topic and reason (\"<topic> <reason>\").")
}

// Gather returns every counter, gauge and histogram of the process as families, sorted by name,
// each series labelled `key`.
func Gather() []Family {
	mu.Lock()
	var fams []Family
	add := func(src map[string]map[string]float64, typ Type) {
		for name, series := range src {
			f := Family{Name: Prefix + name, Type: typ}
			if d, ok := descriptions[name]; ok {
				f.Help = d.help
			}
			for key, v := range series {
				f.Samples = append(f.Samples, Sample{Name: f.Name, Labels: []Label{{"key", key}}, Value: v})
			}
			fams = append(fams, f)
		}
	}
	add(counters, Counter)
	add(gauges, Gauge)
	hs := make([]*Hist, 0, len(histograms))
	for _, h := range histograms {
		hs = append(hs, h)
	}
	mu.Unlock()
	for _, h := range hs {
		fams = append(fams, h.family())
	}
	for i := range fams {
		sortSamples(fams[i].Samples)
	}
	sort.Slice(fams, func(i, j int) bool { return fams[i].Name < fams[j].Name })
	return fams
}

func sortSamples(ss []Sample) {
	sort.SliceStable(ss, func(i, j int) bool {
		a, b := ss[i], ss[j]
		if a.Name != b.Name {
			return a.Name < b.Name
		}
		if ka, kb := a.Label("key"), b.Label("key"); ka != kb {
			return ka < kb
		}
		la, lb := a.Label("le"), b.Label("le")
		if la != lb {
			return parseBound(la) < parseBound(lb)
		}
		return a.Series() < b.Series()
	})
}

func parseBound(s string) float64 {
	v, err := ParseValue(s)
	if err != nil {
		return math.Inf(1)
	}
	return v
}

// WriteText writes families in the text format.
func WriteText(w io.Writer, fams []Family) error {
	bw := bufio.NewWriter(w)
	for _, f := range fams {
		if f.Help != "" {
			fmt.Fprintf(bw, "# HELP %s %s\n", f.Name, escapeHelp(f.Help))
		}
		typ := f.Type
		if typ == "" {
			typ = Untyped
		}
		fmt.Fprintf(bw, "# TYPE %s %s\n", f.Name, typ)
		for _, s := range f.Samples {
			var b strings.Builder
			b.WriteString(s.Name)
			writeLabels(&b, s.Labels)
			b.WriteByte(' ')
			b.WriteString(FormatValue(s.Value))
			b.WriteByte('\n')
			bw.WriteString(b.String())
		}
	}
	return bw.Flush()
}

func writeLabels(b *strings.Builder, ls []Label) {
	if len(ls) == 0 {
		return
	}
	b.WriteByte('{')
	for i, l := range ls {
		if i > 0 {
			b.WriteByte(',')
		}
		b.WriteString(l.Name)
		b.WriteString(`="`)
		b.WriteString(escapeLabel(l.Value))
		b.WriteByte('"')
	}
	b.WriteByte('}')
}

// escapeLabel escapes a label value: backslash, double quote and line feed.
func escapeLabel(s string) string {
	if !strings.ContainsAny(s, "\\\"\n") {
		return s
	}
	r := strings.NewReplacer(`\`, `\\`, `"`, `\"`, "\n", `\n`)
	return r.Replace(s)
}

// escapeHelp escapes a help text: backslash and line feed (quotes stay).
func escapeHelp(s string) string {
	if !strings.ContainsAny(s, "\\\n") {
		return s
	}
	r := strings.NewReplacer(`\`, `\\`, "\n", `\n`)
	return r.Replace(s)
}

// FormatValue writes a value as the format spells it: +Inf, -Inf, NaN, or the shortest decimal.
func FormatValue(v float64) string {
	switch {
	case math.IsInf(v, 1):
		return "+Inf"
	case math.IsInf(v, -1):
		return "-Inf"
	case math.IsNaN(v):
		return "NaN"
	}
	return strconv.FormatFloat(v, 'g', -1, 64)
}

// ParseValue reads a value as FormatValue writes it (and Go's other float spellings).
func ParseValue(s string) (float64, error) {
	switch s {
	case "+Inf", "Inf", "+inf", "inf":
		return math.Inf(1), nil
	case "-Inf", "-inf":
		return math.Inf(-1), nil
	case "NaN", "nan":
		return math.NaN(), nil
	}
	return strconv.ParseFloat(s, 64)
}

// TextHandler serves Gather in the text format: the /metrics endpoint of every process.
func TextHandler() http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		_ = WriteText(w, Gather())
	})
}
