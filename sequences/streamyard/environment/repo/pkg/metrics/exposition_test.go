package metrics_test

import (
	"bytes"
	"math"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"

	"streamyard/pkg/metrics"
)

// The text format written in full (HELP, TYPE, escaping, histograms) and read back. Names are the
// tests' own (counters are process-wide), and checks compare what a test added.

func TestWriteTextWritesHelpTypeAndEscapedLabels(t *testing.T) {
	fams := []metrics.Family{{
		Name: "sy_test_expo_total", Help: "A help text with a \\ backslash\nand a line feed.", Type: metrics.Counter,
		Samples: []metrics.Sample{
			{Name: "sy_test_expo_total", Labels: []metrics.Label{{"key", `say "hi"`}}, Value: 3},
			{Name: "sy_test_expo_total", Labels: []metrics.Label{{"key", "a\\b\nc"}}, Value: 1.5},
		},
	}, {
		Name: "sy_test_expo_ratio", Samples: []metrics.Sample{
			{Name: "sy_test_expo_ratio", Value: math.Inf(1)},
			{Name: "sy_test_expo_ratio", Labels: []metrics.Label{{"key", "neg"}}, Value: math.Inf(-1)},
			{Name: "sy_test_expo_ratio", Labels: []metrics.Label{{"key", "nan"}}, Value: math.NaN()},
		},
	}}
	var b bytes.Buffer
	if err := metrics.WriteText(&b, fams); err != nil {
		t.Fatal(err)
	}
	want := `# HELP sy_test_expo_total A help text with a \\ backslash\nand a line feed.
# TYPE sy_test_expo_total counter
sy_test_expo_total{key="say \"hi\""} 3
sy_test_expo_total{key="a\\b\nc"} 1.5
# TYPE sy_test_expo_ratio untyped
sy_test_expo_ratio +Inf
sy_test_expo_ratio{key="neg"} -Inf
sy_test_expo_ratio{key="nan"} NaN
`
	if b.String() != want {
		t.Errorf("WriteText wrote:\n%s\nwant:\n%s", b.String(), want)
	}
	back, err := metrics.ParseText(&b)
	if err != nil {
		t.Fatal(err)
	}
	if len(back) != 2 || back[0].Help != fams[0].Help || back[0].Type != metrics.Counter || back[1].Type != metrics.Untyped {
		t.Fatalf("read back %+v", back)
	}
	for i, s := range back[0].Samples {
		if s.Label("key") != fams[0].Samples[i].Label("key") || s.Value != fams[0].Samples[i].Value {
			t.Errorf("sample %d read back as %+v, want %+v", i, s, fams[0].Samples[i])
		}
	}
	if v := back[1].Samples[2].Value; !math.IsNaN(v) {
		t.Errorf("NaN read back as %v", v)
	}
}

func TestGatherHasTheCountersGaugesAndHistogramsOfTheProcess(t *testing.T) {
	metrics.Describe("test_gather_total", metrics.Counter, "Things the gather test did.")
	metrics.Inc("test_gather_total", "orders.v2")
	metrics.Set("test_gather_depth", "payments-sink 2", 17)
	h := metrics.NewHistogram("test_gather_seconds", "How long the gather test waited.", []float64{0.1, 1})
	h.Observe("orders.v2", 0.0625)
	h.Observe("orders.v2", 0.5)
	h.Observe("orders.v2", 4)

	fams := metrics.Gather()
	for i := 1; i < len(fams); i++ {
		if fams[i-1].Name >= fams[i].Name {
			t.Fatalf("families not sorted: %s before %s", fams[i-1].Name, fams[i].Name)
		}
	}
	c := metrics.Find(fams, "sy_test_gather_total")
	if c == nil || c.Type != metrics.Counter || c.Help != "Things the gather test did." {
		t.Fatalf("counter family %+v", c)
	}
	if g := metrics.Find(fams, "sy_test_gather_depth"); g == nil || g.Type != metrics.Gauge || g.Samples[0].Label("key") != "payments-sink 2" {
		t.Fatalf("gauge family %+v", g)
	}
	hf := metrics.Find(fams, "sy_test_gather_seconds")
	if hf == nil || hf.Type != metrics.Histogram {
		t.Fatalf("histogram family %+v", hf)
	}
	var names []string
	for _, s := range hf.Samples {
		names = append(names, s.Name+"{le="+s.Label("le")+"}="+metrics.FormatValue(s.Value))
	}
	want := "sy_test_gather_seconds_bucket{le=0.1}=1 sy_test_gather_seconds_bucket{le=1}=2 sy_test_gather_seconds_bucket{le=+Inf}=3 " +
		"sy_test_gather_seconds_count{le=}=3 sy_test_gather_seconds_sum{le=}=4.5625"
	if strings.Join(names, " ") != want {
		t.Errorf("histogram samples\n%s\nwant\n%s", strings.Join(names, " "), want)
	}
}

func TestTextHandlerServesWhatParseTextReads(t *testing.T) {
	metrics.Inc("test_handler_total", "refunds.v1")
	h := metrics.NewHistogram("test_handler_seconds", "Handler test.", nil)
	h.Observe("refunds.v1", 0.2)
	rr := httptest.NewRecorder()
	metrics.TextHandler().ServeHTTP(rr, httptest.NewRequest("GET", "/metrics", nil))
	if ct := rr.Header().Get("Content-Type"); !strings.HasPrefix(ct, "text/plain; version=0.0.4") {
		t.Errorf("content type %q", ct)
	}
	fams, err := metrics.ParseText(rr.Body)
	if err != nil {
		t.Fatal(err)
	}
	if v, ok := metrics.Value(fams, "sy_test_handler_total", "key", "refunds.v1"); !ok || v < 1 {
		t.Errorf("counter read back %v, %v", v, ok)
	}
	f := metrics.Find(fams, "sy_test_handler_seconds")
	if f == nil || f.Type != metrics.Histogram {
		t.Fatalf("the histogram's samples did not join their family: %+v", f)
	}
	if v, ok := metrics.Value(fams, "sy_test_handler_seconds_bucket", "key", "refunds.v1", "le", "0.25"); !ok || v != 1 {
		t.Errorf("bucket le=0.25 = %v, %v (DefBuckets when none are given)", v, ok)
	}
}

func TestParseTextRefusesBrokenLines(t *testing.T) {
	for _, text := range []string{
		"sy_x{key=\"a\"\n",
		"sy_x{key=a} 1\n",
		"sy_x{key=\"a\",key=\"b\"} 1\n",
		"sy_x one\n",
		"sy_x 1 2 3\n",
		"1sy_x 1\n",
		"# TYPE sy_x meter\n",
		"sy_x{le-x=\"1\"} 1\n",
	} {
		if _, err := metrics.ParseText(strings.NewReader(text)); err == nil {
			t.Errorf("ParseText(%q) = nil error", text)
		}
	}
	fams, err := metrics.ParseText(strings.NewReader("# a comment\n\nsy_x{key=\"a\"} 2 1700000000000\n"))
	if err != nil || len(fams) != 1 || fams[0].Samples[0].Value != 2 {
		t.Errorf("a comment, a blank line and a timestamp: %+v, %v", fams, err)
	}
}

func TestNewHistogramReturnsTheSameHistogramAndRefusesOtherBuckets(t *testing.T) {
	a := metrics.NewHistogram("test_same_seconds", "", []float64{1, 2})
	if b := metrics.NewHistogram("test_same_seconds", "", []float64{1, 2}); a != b {
		t.Error("a second NewHistogram with the same buckets is another histogram")
	}
	defer func() {
		if recover() == nil {
			t.Error("other buckets for an existing name did not panic")
		}
	}()
	metrics.NewHistogram("test_same_seconds", "", []float64{1, 3})
}

func TestObserveIsSafeFromManyGoroutines(t *testing.T) {
	h := metrics.NewHistogram("test_concurrent_seconds", "", []float64{1})
	before := h.Snapshot()["k"].Count
	var wg sync.WaitGroup
	for g := 0; g < 8; g++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := 0; i < 500; i++ {
				h.Observe("k", 0.5)
			}
		}()
	}
	wg.Wait()
	d := h.Snapshot()["k"]
	if d.Count-before != 4000 || d.Buckets[0].Count-before != 4000 {
		t.Errorf("count %d, first bucket %d, want 4000 more each", d.Count-before, d.Buckets[0].Count-before)
	}
}
