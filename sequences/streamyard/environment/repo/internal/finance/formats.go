package finance

// Other renderings of an export file, for people and for tools that do not read our CSV layout.
// The CSV file Export writes is the contract (ADR 0011) and is never rewritten; these are views
// of it:
//
//   - json: {"day", "sha256", "sections": {"orders": [{column: value}...], ...}}, values as the
//     file has them (strings), columns as the file names them;
//   - jsonl: one JSON object per row, with "section" added, for loading into a notebook;
//   - summary: per section, the row count and the totals per currency, as text.
//
// A diff renders as text with WriteDiff.

import (
	"encoding/json"
	"fmt"
	"io"
	"sort"
	"strings"

	"streamyard/pkg/money"
)

// Formats are the names RenderFile takes.
var Formats = []string{"csv", "json", "jsonl", "summary"}

// RenderFile writes a file in a format. csv writes the bytes given (the file as it is on disk).
func RenderFile(w io.Writer, format string, f *File, raw []byte) error {
	switch format {
	case "csv":
		_, err := w.Write(raw)
		return err
	case "json":
		return writeJSON(w, f)
	case "jsonl":
		return writeJSONL(w, f)
	case "summary":
		return WriteSummary(w, f)
	}
	return fmt.Errorf("finance: no format %q (%s)", format, strings.Join(Formats, ", "))
}

func writeJSON(w io.Writer, f *File) error {
	sections := map[string][]map[string]string{}
	var order []string
	for _, s := range f.Sections {
		sections[s.Name] = s.Records()
		order = append(order, s.Name)
	}
	enc := json.NewEncoder(w)
	enc.SetIndent("", "  ")
	return enc.Encode(map[string]any{"day": f.Day, "sha256": f.SHA256, "section_order": order, "sections": sections})
}

func writeJSONL(w io.Writer, f *File) error {
	enc := json.NewEncoder(w)
	for _, s := range f.Sections {
		for _, rec := range s.Records() {
			obj := make(map[string]string, len(rec)+1)
			for k, v := range rec {
				obj[k] = v
			}
			obj["section"] = s.Name
			if err := enc.Encode(obj); err != nil {
				return err
			}
		}
	}
	return nil
}

// WriteSummary writes, per section, its row count and its totals per currency.
func WriteSummary(w io.Writer, f *File) error {
	fmt.Fprintf(w, "export of %s, %d bytes, sha256 %s\n", f.Day, f.Size, f.SHA256)
	for _, s := range f.Sections {
		line := fmt.Sprintf("  %-8s %6d rows", s.Name, len(s.Rows))
		if t, err := s.Totals(); err == nil && len(t) > 0 {
			line += "  " + formatTotals(t)
		} else if err != nil {
			line += "  (" + err.Error() + ")"
		}
		fmt.Fprintln(w, line)
	}
	return nil
}

// formatTotals writes totals in currency order: "EUR 12.50, GBP 3.00".
func formatTotals(t money.Totals) string {
	curs := make([]string, 0, len(t))
	for c := range t {
		curs = append(curs, c)
	}
	sort.Strings(curs)
	parts := make([]string, 0, len(curs))
	for _, c := range curs {
		parts = append(parts, money.Amount{Minor: t[c], Currency: c}.String())
	}
	return strings.Join(parts, ", ")
}

// WriteDiff writes a diff for people: per section, the rows added and removed and the changed
// columns of changed rows, at most max rows of each kind (0: all).
func WriteDiff(w io.Writer, diffs []*SectionDiff, max int) {
	same := true
	for _, d := range diffs {
		if d.Empty() {
			fmt.Fprintf(w, "%s: unchanged (%d rows)\n", d.Section, d.Unchanged)
			continue
		}
		same = false
		fmt.Fprintf(w, "%s: %d added, %d removed, %d changed, %d unchanged\n", d.Section, len(d.Added), len(d.Removed), len(d.Changed), d.Unchanged)
		if len(d.OnlyOldColumns) > 0 {
			fmt.Fprintf(w, "  columns only in the old file: %s\n", strings.Join(d.OnlyOldColumns, ", "))
		}
		if len(d.OnlyNewColumns) > 0 {
			fmt.Fprintf(w, "  columns only in the new file: %s\n", strings.Join(d.OnlyNewColumns, ", "))
		}
		if !totalsEqual(d.OldTotals, d.NewTotals) {
			fmt.Fprintf(w, "  totals: %s -> %s\n", orNone(formatTotals(d.OldTotals)), orNone(formatTotals(d.NewTotals)))
		}
		for i, row := range d.Added {
			if max > 0 && i == max {
				fmt.Fprintf(w, "  + ... %d more\n", len(d.Added)-max)
				break
			}
			fmt.Fprintf(w, "  + %s\n", strings.Join(row, ","))
		}
		for i, row := range d.Removed {
			if max > 0 && i == max {
				fmt.Fprintf(w, "  - ... %d more\n", len(d.Removed)-max)
				break
			}
			fmt.Fprintf(w, "  - %s\n", strings.Join(row, ","))
		}
		for i, c := range d.Changed {
			if max > 0 && i == max {
				fmt.Fprintf(w, "  ~ ... %d more\n", len(d.Changed)-max)
				break
			}
			cols := make([]string, 0, len(c.Changed))
			for col := range c.Changed {
				cols = append(cols, col)
			}
			sort.Strings(cols)
			parts := make([]string, 0, len(cols))
			for _, col := range cols {
				parts = append(parts, fmt.Sprintf("%s %s -> %s", col, c.Changed[col][0], c.Changed[col][1]))
			}
			fmt.Fprintf(w, "  ~ %s: %s\n", c.Key, strings.Join(parts, "; "))
		}
	}
	if same {
		fmt.Fprintln(w, "the files have the same rows")
	}
}

func totalsEqual(a, b money.Totals) bool {
	for _, c := range currencies(a, b) {
		if a[c] != b[c] {
			return false
		}
	}
	return true
}

func orNone(s string) string {
	if s == "" {
		return "none"
	}
	return s
}
