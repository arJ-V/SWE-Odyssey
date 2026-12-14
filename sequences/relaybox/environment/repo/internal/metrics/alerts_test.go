package metrics

import (
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"testing"

	"gopkg.in/yaml.v3"
)

// Every metric an alert uses must exist: in the database collector's queries, or registered by
// some process with pkg/metrics (found by name in the sources). An alert on a metric nobody serves
// never fires.
func TestAlertsUseMetricsThatExist(t *testing.T) {
	_, file, _, _ := runtime.Caller(0)
	root := filepath.Join(filepath.Dir(file), "..", "..")
	raw, err := os.ReadFile(filepath.Join(root, "deploy", "alerts.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	var rules struct {
		Groups []struct {
			Rules []struct {
				Alert       string            `yaml:"alert"`
				Expr        string            `yaml:"expr"`
				Labels      map[string]string `yaml:"labels"`
				Annotations map[string]string `yaml:"annotations"`
			} `yaml:"rules"`
		} `yaml:"groups"`
	}
	if err := yaml.Unmarshal(raw, &rules); err != nil {
		t.Fatal(err)
	}
	known := map[string]bool{"relay_dispatch_share": true}
	for _, q := range queries {
		known[q.name] = true
	}
	registered := regexp.MustCompile(`metrics\.Default\.(?:Counter|Gauge)\("([a-z_]+)"`)
	_ = filepath.Walk(root, func(path string, info os.FileInfo, err error) error {
		if err != nil || info.IsDir() || !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
			return nil
		}
		src, _ := os.ReadFile(path)
		for _, m := range registered.FindAllStringSubmatch(string(src), -1) {
			known[m[1]] = true
		}
		return nil
	})
	metric := regexp.MustCompile(`\brelay_[a-z_]+\b`)
	n := 0
	for _, g := range rules.Groups {
		for _, r := range g.Rules {
			n++
			if r.Labels["severity"] != "page" && r.Labels["severity"] != "ticket" {
				t.Errorf("%s: severity %q", r.Alert, r.Labels["severity"])
			}
			runbook := r.Annotations["runbook"]
			if _, err := os.Stat(filepath.Join(root, runbook)); runbook == "" || err != nil {
				t.Errorf("%s: runbook %q does not exist", r.Alert, runbook)
			}
			for _, name := range metric.FindAllString(r.Expr, -1) {
				if !known[name] {
					t.Errorf("%s uses %s, which nothing serves", r.Alert, name)
				}
			}
		}
	}
	if n == 0 {
		t.Fatal("no alerts")
	}
}
