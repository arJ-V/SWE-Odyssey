// Package eventtime is event time as ADR 0004 defines it.
//
//   - An event's time is its payload's occurred_at, in UTC. Never the broker timestamp, never the
//     clock of the process reading it (gate rule C1-time).
//   - Store-local days: a store's day runs from local midnight to local midnight in the store's
//     zone (pkg/stores). Daily figures are by store-local day.
//   - Windows: the watermark of a partition is the highest event time seen on it so far. A window
//     [t, t+size) of that partition closes when the watermark reaches t + size + grace. A record
//     whose window has closed is late. Grace is deploy/pipelines.yaml's (120 s).
package eventtime

import (
	"fmt"
	"os"
	"path/filepath"
	"time"

	"gopkg.in/yaml.v3"
)

// Day is a calendar date.
type Day struct {
	Year  int
	Month time.Month
	Day   int
}

// DayOf returns the local date of an instant in a zone.
func DayOf(t time.Time, zone *time.Location) Day {
	y, m, d := t.In(zone).Date()
	return Day{y, m, d}
}

// ParseDay parses "2006-01-02".
func ParseDay(s string) (Day, error) {
	t, err := time.Parse(time.DateOnly, s)
	if err != nil {
		return Day{}, err
	}
	return Day{t.Year(), t.Month(), t.Day()}, nil
}

// String renders the date as "2006-01-02".
func (d Day) String() string { return fmt.Sprintf("%04d-%02d-%02d", d.Year, d.Month, d.Day) }

// Date returns the date as a time at midnight UTC (the form Postgres's date takes).
func (d Day) Date() time.Time { return time.Date(d.Year, d.Month, d.Day, 0, 0, 0, 0, time.UTC) }

// Start returns the instant the day starts in a zone.
func (d Day) Start(zone *time.Location) time.Time {
	return time.Date(d.Year, d.Month, d.Day, 0, 0, 0, 0, zone).UTC()
}

// End returns the instant the day ends (the next day's start) in a zone.
func (d Day) End(zone *time.Location) time.Time {
	return time.Date(d.Year, d.Month, d.Day+1, 0, 0, 0, 0, zone).UTC()
}

// Next returns the following day.
func (d Day) Next() Day {
	t := d.Date().AddDate(0, 0, 1)
	return Day{t.Year(), t.Month(), t.Day()}
}

// Before reports whether d is before e.
func (d Day) Before(e Day) bool { return d.Date().Before(e.Date()) }

// MinuteStart returns the start of the minute an instant falls in.
func MinuteStart(t time.Time) time.Time { return t.UTC().Truncate(time.Minute) }

// Watermarks tracks the watermark of each partition.
type Watermarks struct {
	m map[int32]time.Time
}

// NewWatermarks returns empty watermarks.
func NewWatermarks() *Watermarks { return &Watermarks{m: map[int32]time.Time{}} }

// Get returns a partition's watermark (zero before its first event).
func (w *Watermarks) Get(p int32) time.Time { return w.m[p] }

// Observe moves a partition's watermark to t if t is later.
func (w *Watermarks) Observe(p int32, t time.Time) {
	if t.After(w.m[p]) {
		w.m[p] = t
	}
}

// Set sets a partition's watermark (restoring it from a sink's state).
func (w *Watermarks) Set(p int32, t time.Time) { w.m[p] = t }

// Closed reports whether the window [start, start+size) is closed under a watermark.
func Closed(start time.Time, size, grace time.Duration, watermark time.Time) bool {
	if watermark.IsZero() {
		return false
	}
	return !watermark.Before(start.Add(size + grace))
}

// Pipelines is deploy/pipelines.yaml.
type Pipelines struct {
	Grace    Duration          `yaml:"grace"`
	Windows  map[string]Window `yaml:"windows"`
	Settings map[string]string `yaml:"settings,omitempty"`
}

// Window is one windowed pipeline.
type Window struct {
	Size  Duration `yaml:"size"`
	Grace Duration `yaml:"grace,omitempty"`
	From  string   `yaml:"from,omitempty"`
}

// Duration is a YAML duration ("120s").
type Duration struct{ time.Duration }

// UnmarshalYAML parses a Go duration string.
func (d *Duration) UnmarshalYAML(n *yaml.Node) error {
	v, err := time.ParseDuration(n.Value)
	if err != nil {
		return err
	}
	d.Duration = v
	return nil
}

// PipelinesPath is where the pipeline settings live.
const PipelinesPath = "deploy/pipelines.yaml"

// LoadPipelines reads deploy/pipelines.yaml of the repository at root (SY_REPO or the working
// directory when root is "").
func LoadPipelines(root string) (*Pipelines, error) {
	if root == "" {
		root = os.Getenv("SY_REPO")
	}
	if root == "" {
		root = "."
	}
	data, err := os.ReadFile(filepath.Join(root, PipelinesPath))
	if err != nil {
		return nil, err
	}
	var p Pipelines
	if err := yaml.Unmarshal(data, &p); err != nil {
		return nil, fmt.Errorf("%s: %w", PipelinesPath, err)
	}
	if p.Grace.Duration <= 0 {
		return nil, fmt.Errorf("%s: grace must be positive", PipelinesPath)
	}
	return &p, nil
}

// GraceOf returns a window's grace (its own, or the default).
func (p *Pipelines) GraceOf(name string) time.Duration {
	if w, ok := p.Windows[name]; ok && w.Grace.Duration > 0 {
		return w.Grace.Duration
	}
	return p.Grace.Duration
}
