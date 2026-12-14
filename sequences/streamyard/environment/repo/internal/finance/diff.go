package finance

// What changed between two export files, usually two runs of the same day: finance asks "what is
// different in today's re-run" before they load it. Rows are matched within a section by the
// section's id column (SectionSpec.Key); a row whose id appears more than once in a file is
// matched by occurrence (the first with the first, and so on), so a file with repeated ids still
// diffs row for row. Matched rows are compared column by column over the columns both files have;
// a column only one file has is reported once per section, not once per row.

import (
	"fmt"
	"sort"

	"streamyard/pkg/money"
)

// RowChange is one changed row: the columns that differ, old and new values.
type RowChange struct {
	Key     string               `json:"key"`
	Changed map[string][2]string `json:"changed"`
}

// SectionDiff is what changed in one section.
type SectionDiff struct {
	Section        string       `json:"section"`
	Added          [][]string   `json:"added,omitempty"`   // rows only in the new file
	Removed        [][]string   `json:"removed,omitempty"` // rows only in the old file
	Changed        []RowChange  `json:"changed,omitempty"`
	OnlyOldColumns []string     `json:"only_old_columns,omitempty"`
	OnlyNewColumns []string     `json:"only_new_columns,omitempty"`
	OldTotals      money.Totals `json:"old_totals,omitempty"`
	NewTotals      money.Totals `json:"new_totals,omitempty"`
	Unchanged      int          `json:"unchanged"`
}

// Empty reports whether the section is the same in both files.
func (d *SectionDiff) Empty() bool {
	return len(d.Added) == 0 && len(d.Removed) == 0 && len(d.Changed) == 0 &&
		len(d.OnlyOldColumns) == 0 && len(d.OnlyNewColumns) == 0
}

// Diff compares two files section by section, in the order of SectionSpecs and then any other
// section either file has.
func Diff(old, new *File) []*SectionDiff {
	var names []string
	seen := map[string]bool{}
	for _, s := range SectionSpecs {
		names = append(names, s.Name)
		seen[s.Name] = true
	}
	for _, f := range []*File{old, new} {
		for _, s := range f.Sections {
			if !seen[s.Name] {
				names = append(names, s.Name)
				seen[s.Name] = true
			}
		}
	}
	var out []*SectionDiff
	for _, name := range names {
		a, b := old.Section(name), new.Section(name)
		if a == nil && b == nil {
			continue
		}
		out = append(out, diffSection(name, a, b))
	}
	return out
}

type keyedRow struct {
	key string
	row []string
}

// keyed indexes a section's rows by id and occurrence.
func keyed(s *Section) ([]keyedRow, map[string][]string) {
	if s == nil {
		return nil, map[string][]string{}
	}
	ki := 0
	if spec, ok := Spec(s.Name); ok {
		if i := s.Col(spec.Key); i >= 0 {
			ki = i
		}
	}
	count := map[string]int{}
	var order []keyedRow
	index := map[string][]string{}
	for _, row := range s.Rows {
		id := row[ki]
		count[id]++
		k := id
		if count[id] > 1 {
			k = fmt.Sprintf("%s#%d", id, count[id])
		}
		order = append(order, keyedRow{k, row})
		index[k] = row
	}
	return order, index
}

func diffSection(name string, a, b *Section) *SectionDiff {
	d := &SectionDiff{Section: name}
	ao, ai := keyed(a)
	bo, bi := keyed(b)
	var aCols, bCols []string
	if a != nil {
		aCols = a.Columns
		d.OldTotals, _ = a.Totals()
	}
	if b != nil {
		bCols = b.Columns
		d.NewTotals, _ = b.Totals()
	}
	common := map[string][2]int{}
	for i, c := range aCols {
		if j := indexOf(bCols, c); j >= 0 {
			common[c] = [2]int{i, j}
		} else {
			d.OnlyOldColumns = append(d.OnlyOldColumns, c)
		}
	}
	for _, c := range bCols {
		if indexOf(aCols, c) < 0 {
			d.OnlyNewColumns = append(d.OnlyNewColumns, c)
		}
	}
	cols := make([]string, 0, len(common))
	for c := range common {
		cols = append(cols, c)
	}
	sort.Strings(cols)
	for _, kr := range ao {
		nb, ok := bi[kr.key]
		if !ok {
			d.Removed = append(d.Removed, kr.row)
			continue
		}
		ch := map[string][2]string{}
		for _, c := range cols {
			ij := common[c]
			if kr.row[ij[0]] != nb[ij[1]] {
				ch[c] = [2]string{kr.row[ij[0]], nb[ij[1]]}
			}
		}
		if len(ch) == 0 {
			d.Unchanged++
		} else {
			d.Changed = append(d.Changed, RowChange{Key: kr.key, Changed: ch})
		}
	}
	for _, kr := range bo {
		if _, ok := ai[kr.key]; !ok {
			d.Added = append(d.Added, kr.row)
		}
	}
	return d
}

func indexOf(xs []string, x string) int {
	for i, v := range xs {
		if v == x {
			return i
		}
	}
	return -1
}
