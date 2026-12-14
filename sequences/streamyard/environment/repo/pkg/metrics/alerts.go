package metrics

// deploy/alerts.yaml (ADR 0013): the alerts the platform's monitoring evaluates on our metrics,
// each with a runbook. LoadAlerts reads and checks the file; ParseExpr reads the part of PromQL the
// file uses; Eval says whether an expression holds between two scrapes of a process, so a test can
// drive a consumer into a state and check that the alert that should page does, without a
// Prometheus server. The expressions:
//
//	<metric>{key="v"} <op> <number>                     a gauge or counter now
//	rate(<metric>{key="v"}[<range>]) <op> <number>      growth per second
//	increase(<metric>{key="v"}[<range>]) <op> <number>  growth over the range
//
// with op one of > >= < <= == != and the label matcher optional. rate is a counter's growth
// between the scrapes per second, increase that rate times the range (Prometheus extrapolates the
// same way); a counter that went down restarted and counts from zero, as does one missing from the
// first scrape (counters here are made by their first increment).

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

// AlertsPath is where the alerts live in the repository.
const AlertsPath = "deploy/alerts.yaml"

// Alert is one entry of deploy/alerts.yaml.
type Alert struct {
	Name     string `yaml:"name"`
	Expr     string `yaml:"expr"`
	For      string `yaml:"for"`
	Severity string `yaml:"severity"` // page wakes the on-call; ticket waits for working hours
	Summary  string `yaml:"summary"`
	Runbook  string `yaml:"runbook"`
}

var alertName = regexp.MustCompile(`^[A-Z][A-Za-z0-9]+$`)

// LoadAlerts reads deploy/alerts.yaml of the repository at root and checks every alert: a
// CamelCase name used once, severity page or ticket, a `for` duration, a summary, an expression
// ParseExpr reads and a runbook under docs/runbooks/ that exists.
func LoadAlerts(root string) ([]Alert, error) {
	data, err := os.ReadFile(filepath.Join(root, AlertsPath))
	if err != nil {
		return nil, err
	}
	var f struct {
		Alerts []Alert `yaml:"alerts"`
	}
	dec := yaml.NewDecoder(strings.NewReader(string(data)))
	dec.KnownFields(true)
	if err := dec.Decode(&f); err != nil {
		return nil, fmt.Errorf("%s: %w", AlertsPath, err)
	}
	var problems []string
	seen := map[string]bool{}
	for i, a := range f.Alerts {
		where := fmt.Sprintf("%s: alert %d (%s)", AlertsPath, i+1, a.Name)
		if seen[a.Name] {
			problems = append(problems, where+": name used twice")
		}
		seen[a.Name] = true
		for _, msg := range a.check(root) {
			problems = append(problems, where+": "+msg)
		}
	}
	if len(problems) > 0 {
		return nil, fmt.Errorf("%s", strings.Join(problems, "\n"))
	}
	return f.Alerts, nil
}

func (a Alert) check(root string) []string {
	var out []string
	if !alertName.MatchString(a.Name) {
		out = append(out, fmt.Sprintf("name %q is not CamelCase", a.Name))
	}
	if a.Severity != "page" && a.Severity != "ticket" {
		out = append(out, fmt.Sprintf("severity %q is not page or ticket", a.Severity))
	}
	if _, err := ParseDuration(a.For); err != nil {
		out = append(out, "for: "+err.Error())
	}
	if strings.TrimSpace(a.Summary) == "" {
		out = append(out, "no summary")
	}
	if _, err := ParseExpr(a.Expr); err != nil {
		out = append(out, "expr: "+err.Error())
	}
	if !strings.HasPrefix(a.Runbook, "docs/runbooks/") || !strings.HasSuffix(a.Runbook, ".md") {
		out = append(out, fmt.Sprintf("runbook %q is not a file under docs/runbooks/", a.Runbook))
	} else if _, err := os.Stat(filepath.Join(root, a.Runbook)); err != nil {
		out = append(out, fmt.Sprintf("runbook %s does not exist", a.Runbook))
	}
	return out
}

var durationPart = regexp.MustCompile(`^([0-9]+)(ms|s|m|h|d|w)`)

// ParseDuration reads a PromQL duration: <n><unit> parts from the largest unit to the smallest,
// units ms, s, m, h, d, w (30s, 10m, 1h30m, 0m).
func ParseDuration(s string) (time.Duration, error) {
	units := []struct {
		name string
		d    time.Duration
	}{{"w", 7 * 24 * time.Hour}, {"d", 24 * time.Hour}, {"h", time.Hour}, {"m", time.Minute}, {"s", time.Second}, {"ms", time.Millisecond}}
	var total time.Duration
	last := -1
	rest := s
	for rest != "" {
		m := durationPart.FindStringSubmatch(rest)
		if m == nil {
			return 0, fmt.Errorf("bad duration %q", s)
		}
		i := 0
		for units[i].name != m[2] {
			i++
		}
		if i <= last {
			return 0, fmt.Errorf("bad duration %q: units go from largest to smallest, once each", s)
		}
		last = i
		n, _ := strconv.ParseInt(m[1], 10, 64)
		total += time.Duration(n) * units[i].d
		rest = rest[len(m[0]):]
	}
	if last < 0 {
		return 0, fmt.Errorf("bad duration %q", s)
	}
	return total, nil
}

// Expr is a parsed alert expression.
type Expr struct {
	Func      string // "", "rate" or "increase"
	Metric    string
	Key       string // the key label's value; "" matches every series
	Range     time.Duration
	Op        string
	Threshold float64
}

var exprForm = regexp.MustCompile(`^(?:(rate|increase)\(\s*)?([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{key="([^"]*)"\})?(?:\[([0-9a-z]+)\]\s*\))?\s*(>=|<=|==|!=|>|<)\s*([-+]?[0-9][0-9.eE+-]*)$`)

// ParseExpr reads an alert expression.
func ParseExpr(s string) (Expr, error) {
	m := exprForm.FindStringSubmatch(strings.TrimSpace(s))
	if m == nil {
		return Expr{}, fmt.Errorf("%q: want <metric>, rate(<metric>[<range>]) or increase(<metric>[<range>]), an operator and a number", s)
	}
	e := Expr{Func: m[1], Metric: m[2], Key: m[3], Op: m[5]}
	if (e.Func == "") != (m[4] == "") {
		return Expr{}, fmt.Errorf("%q: a range goes with rate or increase, and only with them", s)
	}
	var err error
	if e.Threshold, err = strconv.ParseFloat(m[6], 64); err != nil {
		return Expr{}, fmt.Errorf("%q: threshold %q: %w", s, m[6], err)
	}
	if e.Func != "" {
		if e.Range, err = ParseDuration(m[4]); err != nil || e.Range <= 0 {
			return Expr{}, fmt.Errorf("%q: the range must be a duration longer than zero", s)
		}
	}
	return e, nil
}

// Firing is one series for which an expression holds, and its value.
type Firing struct {
	Series string
	Value  float64
}

// Eval returns the series for which the expression holds, given two scrapes taken elapsed apart
// (before is unused by an instant expression), sorted.
func (e Expr) Eval(before, after []Family, elapsed time.Duration) ([]Firing, error) {
	if e.Func != "" && elapsed <= 0 {
		return nil, fmt.Errorf("metrics: %s needs two scrapes some time apart", e.Func)
	}
	prev := map[string]float64{}
	for _, s := range e.selected(before) {
		prev[s.Series()] = s.Value
	}
	var out []Firing
	for _, s := range e.selected(after) {
		v := s.Value
		if e.Func != "" {
			p, ok := prev[s.Series()]
			if ok && v >= p {
				v -= p
			}
			v /= elapsed.Seconds()
			if e.Func == "increase" {
				v *= e.Range.Seconds()
			}
		}
		if compare(v, e.Op, e.Threshold) {
			out = append(out, Firing{Series: s.Series(), Value: v})
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Series < out[j].Series })
	return out, nil
}

func (e Expr) selected(fams []Family) []Sample {
	var out []Sample
	for _, f := range fams {
		for _, s := range f.Samples {
			if s.Name == e.Metric && (e.Key == "" || s.Label("key") == e.Key) {
				out = append(out, s)
			}
		}
	}
	return out
}

func compare(v float64, op string, t float64) bool {
	switch op {
	case ">":
		return v > t
	case ">=":
		return v >= t
	case "<":
		return v < t
	case "<=":
		return v <= t
	case "==":
		return v == t
	}
	return v != t
}
