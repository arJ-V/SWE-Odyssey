package finance

// Checking a run against its file. A run row records what its file held when Export wrote it: the
// file's SHA-256, the number of orders and refunds, and the totals per currency of each section's
// amounts. Finance reconciles against the row; the file is what they load. Check says whether the
// two still agree: the file is there, has the checksum, is the right day, and its sections count
// and sum to what the row says.
//
// Check compares a file with its own run, nothing else. It does not recompute a section from the
// tables (a re-export does that) and does not compare one section with another: the orders of a
// day and the stores' daily totals are cut differently (by each order's store-local day, and by
// what sy-daily holds) and are reconciled by finance, not here.

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"

	"streamyard/pkg/money"
)

// Problem is one way a file differs from its run.
type Problem struct {
	What string `json:"what"`
	Want string `json:"want,omitempty"`
	Got  string `json:"got,omitempty"`
}

func (p Problem) String() string {
	switch {
	case p.Want == "" && p.Got == "":
		return p.What
	case p.Got == "":
		return p.What + ": " + p.Want
	}
	return fmt.Sprintf("%s: run says %s, file has %s", p.What, p.Want, p.Got)
}

// Check compares a parsed file with its run. No problems means they agree.
func Check(run *Run, f *File) []Problem {
	var out []Problem
	add := func(what, want, got string) { out = append(out, Problem{What: what, Want: want, Got: got}) }
	if f.SHA256 != run.SHA256 {
		add("checksum", short(run.SHA256), short(f.SHA256))
	}
	if f.Day != run.Day.String() {
		add("day", run.Day.String(), f.Day)
	}
	for _, spec := range SectionSpecs {
		if f.Section(spec.Name) == nil {
			out = append(out, Problem{What: "section " + spec.Name + " missing"})
		}
	}
	if s := f.Section("orders"); s != nil && len(s.Rows) != run.OrderCount {
		add("orders", fmt.Sprint(run.OrderCount), fmt.Sprint(len(s.Rows)))
	}
	if s := f.Section("refunds"); s != nil && len(s.Rows) != run.RefundCount {
		add("refunds", fmt.Sprint(run.RefundCount), fmt.Sprint(len(s.Rows)))
	}
	for _, c := range []struct {
		section string
		want    money.Totals
	}{{"orders", run.OrdersGross}, {"refunds", run.Refunds}, {"daily", run.DailyGross}} {
		s := f.Section(c.section)
		if s == nil {
			continue
		}
		got, err := s.Totals()
		if err != nil {
			out = append(out, Problem{What: err.Error()})
			continue
		}
		for _, cur := range currencies(c.want, got) {
			if c.want[cur] != got[cur] {
				add(c.section+" total "+cur, money.Format(c.want[cur], cur), money.Format(got[cur], cur))
			}
		}
	}
	return out
}

// CheckFile reads a run's file under the export directory and checks it. A run without a file
// path (one whose export failed after its row was written) and a file that is not there are
// problems, not errors; an error is a file that is there and cannot be read.
func CheckFile(run *Run, dir string) ([]Problem, error) {
	if run.Path == "" {
		return []Problem{{What: "no file recorded (the run did not finish)"}}, nil
	}
	data, err := os.ReadFile(filepath.Join(dir, run.Path))
	if errors.Is(err, os.ErrNotExist) {
		return []Problem{{What: "file not in " + dir, Want: run.Path}}, nil
	}
	if err != nil {
		return nil, err
	}
	f, err := ParseFile(data)
	if err != nil {
		return []Problem{{What: err.Error()}}, nil
	}
	return Check(run, f), nil
}

// currencies is the sorted union of two totals' currencies, zero entries included (a run row
// records a currency with a zero total when a section had rows that summed to zero).
func currencies(a, b money.Totals) []string {
	seen := map[string]bool{}
	for c := range a {
		seen[c] = true
	}
	for c := range b {
		seen[c] = true
	}
	out := make([]string, 0, len(seen))
	for c := range seen {
		out = append(out, c)
	}
	sort.Strings(out)
	return out
}

func short(sha string) string {
	if len(sha) > 12 {
		return sha[:12]
	}
	return sha
}
