package streamctl

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"

	"streamyard/internal/procs"
)

// The repository's own review commands pass on it: its ledger lints, its contracts keep their
// history, its alerts load (as `go test ./pkg/ledger ./pkg/registry ./pkg/metrics` checks them).
func TestReviewCommandsPassOnTheRepository(t *testing.T) {
	for _, tc := range []struct {
		args []string
		want string
	}{
		{[]string{"ops", "lint"}, "ops lint: "},
		{[]string{"schemas", "history"}, "orders.v2-value"},
		{[]string{"alerts"}, "valid (deploy/alerts.yaml)\n"},
	} {
		code, out, errOut := scRun(t, tc.args...)
		if code != 0 || !strings.Contains(out, tc.want) {
			t.Errorf("%v: exit %d, %s\n%s", tc.args, code, errOut, out)
		}
	}
	if code, out, _ := scRun(t, "schemas", "history", "orders.v2-value"); code != 0 || strings.Contains(out, "refunds") {
		t.Errorf("one subject: exit %d\n%s", code, out)
	}
	if code, _, errOut := scRun(t, "schemas", "history", "prices.v1-value"); code != 1 || !strings.Contains(errOut, "not a subject of schemas/") {
		t.Errorf("unknown subject: exit %d %q", code, errOut)
	}
}

// alerts --scrape reads a process's endpoint twice and evaluates each alert over the interval.
func TestAlertsEvaluateTwoScrapes(t *testing.T) {
	var scrapes atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		n := scrapes.Add(1)
		fmt.Fprintf(w, "# TYPE sy_consume_retries_total counter\nsy_consume_retries_total{key=\"payments.v1\"} %d\n", (n-1)*50)
		fmt.Fprintf(w, "# TYPE sy_consumer_lag gauge\nsy_consumer_lag{key=\"payments-sink\"} 12\n")
	}))
	defer srv.Close()
	code, out, errOut := scRun(t, "alerts", "--scrape", srv.URL, "--over", "200ms")
	if code != 0 {
		t.Fatalf("exit %d: %s", code, errOut)
	}
	for _, want := range []string{
		"ConsumerRetrying     HOLDS   sy_consume_retries_total{key=\"payments.v1\"} = ",
		"ConsumerLagHigh      ok\n",
		"alerts: 1 of 4 hold over ",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("output lacks %q:\n%s", want, out)
		}
	}
	if scrapes.Load() != 2 {
		t.Errorf("%d scrapes, want 2", scrapes.Load())
	}
	if code, _, _ := scRun(t, "alerts", "--scrape", srv.URL, "--over", "0s"); code != 2 {
		t.Errorf("--over 0s: exit %d, want 2", code)
	}
}

// up, down and status keep the deployed environment's processes and each sandbox's apart.
func TestRunDirectoryFollowsTheNamespace(t *testing.T) {
	t.Setenv("SY_NAMESPACE", "")
	if runDir("/r") != "/r/var/run" || logDir("/r") != "/r/var/log" {
		t.Errorf("deployed: %s %s", runDir("/r"), logDir("/r"))
	}
	t.Setenv("SY_NAMESPACE", "sbx2")
	if runDir("/r") != "/r/var/run/sbx2" || procs.LogDir("/r") != "/r/var/log/sbx2" {
		t.Errorf("sandbox: %s %s", runDir("/r"), procs.LogDir("/r"))
	}
}
