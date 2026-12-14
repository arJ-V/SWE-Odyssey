package metrics_test

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"

	"streamyard/pkg/consume"
	"streamyard/pkg/consume/consumetest"
	"streamyard/pkg/metrics"
)

// The repository's alerts (deploy/alerts.yaml) parse, name a severity and a runbook that exists,
// and read our metrics (sy_*). This holds at every release.
func TestTheRepositorysAlertsAreValid(t *testing.T) {
	alerts, err := metrics.LoadAlerts("../..")
	if err != nil {
		t.Fatal(err)
	}
	for _, a := range alerts {
		if e, _ := metrics.ParseExpr(a.Expr); !strings.HasPrefix(e.Metric, metrics.Prefix) {
			t.Errorf("%s: %s is not one of our metrics", a.Name, e.Metric)
		}
	}
}

func TestLoadAlertsSaysWhatIsWrongWithEachAlert(t *testing.T) {
	root := t.TempDir()
	for path, body := range map[string]string{
		"docs/runbooks/on-call.md": "# on call\n",
		metrics.AlertsPath: `alerts:
  - {name: lowercase, expr: sy_x > 1, for: 5m, severity: page, summary: s, runbook: docs/runbooks/on-call.md}
  - {name: NoRunbook, expr: sy_x > 1, for: 5m, severity: ticket, summary: s, runbook: docs/runbooks/missing.md}
  - {name: BadExpr, expr: "avg_over_time(sy_x[5m]) > 1", for: 5 minutes, severity: sms, summary: "", runbook: README.md}
  - {name: NoRunbook, expr: sy_x > 1, for: 0m, severity: ticket, summary: s, runbook: docs/runbooks/on-call.md}
`,
	} {
		if err := os.MkdirAll(filepath.Dir(filepath.Join(root, path)), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(root, path), []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	_, err := metrics.LoadAlerts(root)
	if err == nil {
		t.Fatal("LoadAlerts accepted a broken file")
	}
	for _, want := range []string{
		`alert 1 (lowercase): name "lowercase" is not CamelCase`,
		"alert 2 (NoRunbook): runbook docs/runbooks/missing.md does not exist",
		`alert 3 (BadExpr): severity "sms" is not page or ticket`,
		"alert 3 (BadExpr): for: bad duration",
		"alert 3 (BadExpr): no summary",
		"alert 3 (BadExpr): expr:",
		`alert 3 (BadExpr): runbook "README.md" is not a file under docs/runbooks/`,
		"alert 4 (NoRunbook): name used twice",
	} {
		if !strings.Contains(err.Error(), want) {
			t.Errorf("error lacks %q:\n%v", want, err)
		}
	}
}

func TestParseDurationAndExpr(t *testing.T) {
	for in, want := range map[string]time.Duration{"0m": 0, "30s": 30 * time.Second, "1h30m": 90 * time.Minute, "1d": 24 * time.Hour} {
		if got, err := metrics.ParseDuration(in); err != nil || got != want {
			t.Errorf("ParseDuration(%q) = %v, %v", in, got, err)
		}
	}
	for _, bad := range []string{"", "10", "5 m", "30m1h", "1h1h", "1.5h"} {
		if _, err := metrics.ParseDuration(bad); err == nil {
			t.Errorf("ParseDuration(%q) = nil error", bad)
		}
	}
	e, err := metrics.ParseExpr(`increase(sy_consume_retries_total{key="orders.v2"}[10m]) > 20`)
	if err != nil || e.Func != "increase" || e.Metric != "sy_consume_retries_total" || e.Key != "orders.v2" || e.Range != 10*time.Minute || e.Op != ">" || e.Threshold != 20 {
		t.Errorf("ParseExpr: %+v, %v", e, err)
	}
	for _, bad := range []string{"sy_x", "> 5", "sum(sy_x) > 1", "rate(sy_x) > 1", "sy_x[5m] > 1", "rate(sy_x[0s]) > 1", `sy_x{reason="a"} > 1`} {
		if _, err := metrics.ParseExpr(bad); err == nil {
			t.Errorf("ParseExpr(%q) = nil error", bad)
		}
	}
}

func TestEvalInstantRateAndIncrease(t *testing.T) {
	scrape := func(text string) []metrics.Family {
		fams, err := metrics.ParseText(strings.NewReader(text))
		if err != nil {
			t.Fatal(err)
		}
		return fams
	}
	before := scrape("sy_r_total{key=\"orders.v2\"} 100\nsy_r_total{key=\"payments.v1\"} 50\nsy_r_total{key=\"refunds.v1\"} 900\n")
	after := scrape("sy_r_total{key=\"orders.v2\"} 160\nsy_r_total{key=\"payments.v1\"} 51\nsy_r_total{key=\"refunds.v1\"} 5\n" +
		"sy_r_total{key=\"audit\"} 30\nsy_g{key=\"orders-sink\"} 25000\n")
	eval := func(expr string) string {
		e, err := metrics.ParseExpr(expr)
		if err != nil {
			t.Fatal(err)
		}
		fs, err := e.Eval(before, after, time.Minute)
		if err != nil {
			t.Fatal(err)
		}
		var out []string
		for _, f := range fs {
			out = append(out, f.Series+"="+metrics.FormatValue(f.Value))
		}
		return strings.Join(out, " ")
	}
	if got := eval("sy_g > 20000"); got != `sy_g{key="orders-sink"}=25000` {
		t.Errorf("instant: %s", got)
	}
	// 60 s apart: orders grew 60, payments 1, refunds restarted (5 since), audit is new (30).
	if got := eval("rate(sy_r_total[5m]) >= 0.5"); got != `sy_r_total{key="audit"}=0.5 sy_r_total{key="orders.v2"}=1` {
		t.Errorf("rate: %s", got)
	}
	if got := eval(`increase(sy_r_total[10m]) > 20`); got != `sy_r_total{key="audit"}=300 sy_r_total{key="orders.v2"}=600 sy_r_total{key="refunds.v1"}=50` {
		t.Errorf("increase: %s", got)
	}
	if got := eval(`increase(sy_r_total{key="payments.v1"}[10m]) > 5`); got != `sy_r_total{key="payments.v1"}=10` {
		t.Errorf("one key: %s", got)
	}
}

// The runner's counters are what the repository's consumer alerts read: a handler that keeps
// failing with a transient error makes ConsumerRetrying hold and DeadLettersRising not; a healthy
// consumer makes neither hold.
func TestConsumerAlertsFollowTheRunnersCounters(t *testing.T) {
	alerts, err := metrics.LoadAlerts("../..")
	if err != nil {
		t.Fatal(err)
	}
	exprs := map[string]metrics.Expr{}
	for _, a := range alerts {
		exprs[a.Name], _ = metrics.ParseExpr(a.Expr)
	}
	retrying, letters := exprs["ConsumerRetrying"], exprs["DeadLettersRising"]
	if retrying.Metric == "" || letters.Metric == "" {
		t.Fatal("deploy/alerts.yaml lacks ConsumerRetrying or DeadLettersRising")
	}
	holds := func(e metrics.Expr, before []metrics.Family, start time.Time) []metrics.Firing {
		fs, err := e.Eval(before, metrics.Gather(), time.Since(start))
		if err != nil {
			t.Fatal(err)
		}
		return fs
	}

	c := consumetest.New(t, map[string]int32{"alerts.test": 1})
	c.ProduceN(t, "alerts.test", 0, 3, consumetest.Values("a-"))
	cfg := consume.Config{Service: "sy-test", Group: "alerts-test", Topics: []string{"alerts.test"},
		Log: slog.New(slog.NewTextHandler(io.Discard, nil)), CommitInterval: 100 * time.Millisecond}
	before, start := metrics.Gather(), time.Now()
	stop := c.Start(t, cfg, func(context.Context, *kgo.Record) error { return nil })
	c.WaitCommitted(t, "alerts-test", "alerts.test", map[int32]int64{0: 3}, 10*time.Second)
	stop()
	if f := append(holds(retrying, before, start), holds(letters, before, start)...); len(f) != 0 {
		t.Errorf("a healthy consumer makes an alert hold: %+v", f)
	}

	retries := func(fams []metrics.Family) float64 {
		v, ok := metrics.Value(fams, "sy_consume_retries_total", "key", "alerts.test")
		if !ok {
			return 0
		}
		return v
	}
	cfg.Group = "alerts-test-failing"
	down := errors.New("database unavailable")
	before, start = metrics.Gather(), time.Now()
	stop = c.Start(t, cfg, func(context.Context, *kgo.Record) error { return down })
	for deadline := time.Now().Add(10 * time.Second); retries(metrics.Gather())-retries(before) < 25 && time.Now().Before(deadline); {
		time.Sleep(20 * time.Millisecond)
	}
	stop()
	if f := holds(retrying, before, start); len(f) != 1 || f[0].Series != `sy_consume_retries_total{key="alerts.test"}` {
		t.Errorf("a partition retrying its first record: ConsumerRetrying holds for %+v", f)
	}
	if f := holds(letters, before, start); len(f) != 0 {
		t.Errorf("retries are not dead letters: DeadLettersRising holds for %+v", f)
	}
}
