package finance

// Reading an export file back. Export (export.go) writes one CSV file per run:
//
//	# streamyard finance export,<day>
//	section,orders
//	<header of the orders section>
//	<one record per order>
//	section,refunds
//	<header>
//	<records>
//	section,daily
//	<header>
//	<records>
//
// ReadFile parses that shape without knowing the sections' columns: a section is its name, the
// header record that follows its "section" record, and the records up to the next "section"
// record. Code that reads a file names the columns it needs (Section.Col) and so keeps working
// when a column is added, as ADR 0011 allows. The columns this package relies on are the ones
// finance reconciles on: an id first, the currency, and the section's amount (SectionSpecs).

import (
	"bytes"
	"crypto/sha256"
	"encoding/csv"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"

	"streamyard/pkg/money"
)

// FileTitle is the first field of an export file's first record.
const FileTitle = "# streamyard finance export"

// SectionSpec is what this package needs of a section: its id column (the first), the column its
// amounts are in and the column naming their currency.
type SectionSpec struct {
	Name     string
	Key      string
	Amount   string
	Currency string
}

// SectionSpecs are the sections of an export file, in the order Export writes them.
var SectionSpecs = []SectionSpec{
	{Name: "orders", Key: "order_id", Amount: "gross_minor", Currency: "currency"},
	{Name: "refunds", Key: "refund_id", Amount: "amount_minor", Currency: "currency"},
	{Name: "daily", Key: "store_id", Amount: "gross_minor", Currency: "currency"},
}

// Spec returns the spec of a section.
func Spec(name string) (SectionSpec, bool) {
	for _, s := range SectionSpecs {
		if s.Name == name {
			return s, true
		}
	}
	return SectionSpec{}, false
}

// File is a parsed export file.
type File struct {
	Day      string
	Sections []*Section
	SHA256   string // of the bytes parsed
	Size     int
}

// Section is one section of a file.
type Section struct {
	Name    string
	Columns []string
	Rows    [][]string
	Line    int // the line of its "section" record, from 1
}

// ErrNotAnExport is returned for a file that does not start with the export's title record.
var ErrNotAnExport = errors.New("finance: not an export file (no title record)")

// ParseFile parses an export file.
func ParseFile(data []byte) (*File, error) {
	sum := sha256.Sum256(data)
	f := &File{SHA256: hex.EncodeToString(sum[:]), Size: len(data)}
	r := csv.NewReader(bytes.NewReader(data))
	r.FieldsPerRecord = -1
	r.ReuseRecord = false
	first, err := r.Read()
	if err == io.EOF || (err == nil && (len(first) != 2 || first[0] != FileTitle)) {
		return nil, ErrNotAnExport
	}
	if err != nil {
		return nil, fmt.Errorf("finance: %w", err)
	}
	f.Day = first[1]
	var cur *Section
	for {
		rec, err := r.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("finance: %w", err) // a csv.ParseError names its line
		}
		line, _ := r.FieldPos(0)
		if len(rec) == 2 && rec[0] == "section" {
			if f.Section(rec[1]) != nil {
				return nil, fmt.Errorf("finance: line %d: section %s appears twice", line, rec[1])
			}
			cur = &Section{Name: rec[1], Line: line}
			f.Sections = append(f.Sections, cur)
			continue
		}
		switch {
		case cur == nil:
			return nil, fmt.Errorf("finance: line %d: a record before the first section", line)
		case cur.Columns == nil:
			cur.Columns = rec
		case len(rec) != len(cur.Columns):
			return nil, fmt.Errorf("finance: line %d: %d fields in section %s, whose header has %d", line, len(rec), cur.Name, len(cur.Columns))
		default:
			cur.Rows = append(cur.Rows, rec)
		}
	}
	for _, s := range f.Sections {
		if s.Columns == nil {
			return nil, fmt.Errorf("finance: line %d: section %s has no header", s.Line, s.Name)
		}
	}
	return f, nil
}

// ReadFile reads and parses an export file.
func ReadFile(path string) (*File, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	return ParseFile(data)
}

// Section returns the section of that name, or nil.
func (f *File) Section(name string) *Section {
	for _, s := range f.Sections {
		if s.Name == name {
			return s
		}
	}
	return nil
}

// Col returns the index of a column, or -1.
func (s *Section) Col(name string) int {
	for i, c := range s.Columns {
		if c == name {
			return i
		}
	}
	return -1
}

// Value returns a row's value of a column ("" when the section has no such column).
func (s *Section) Value(row []string, col string) string {
	if i := s.Col(col); i >= 0 && i < len(row) {
		return row[i]
	}
	return ""
}

// Totals sums a section's amounts per currency, as the run row records them. It fails on a
// section without the spec's columns or with an amount that is not an integer of minor units.
func (s *Section) Totals() (money.Totals, error) {
	spec, ok := Spec(s.Name)
	if !ok {
		return nil, fmt.Errorf("finance: section %s has no amount column this package knows", s.Name)
	}
	ai, ci := s.Col(spec.Amount), s.Col(spec.Currency)
	if ai < 0 || ci < 0 {
		return nil, fmt.Errorf("finance: section %s lacks %s or %s", s.Name, spec.Amount, spec.Currency)
	}
	t := money.Totals{}
	for n, row := range s.Rows {
		v, err := strconv.ParseInt(row[ai], 10, 64)
		if err != nil {
			return nil, fmt.Errorf("finance: section %s row %d: %s %q is not minor units", s.Name, n+1, spec.Amount, row[ai])
		}
		cur := strings.TrimSpace(row[ci])
		if len(cur) != 3 {
			return nil, fmt.Errorf("finance: section %s row %d: currency %q", s.Name, n+1, row[ci])
		}
		t.Add(v, cur)
	}
	return t, nil
}

// Records returns the section's rows as maps from column to value, for JSON.
func (s *Section) Records() []map[string]string {
	out := make([]map[string]string, 0, len(s.Rows))
	for _, row := range s.Rows {
		m := make(map[string]string, len(s.Columns))
		for i, c := range s.Columns {
			m[c] = row[i]
		}
		out = append(out, m)
	}
	return out
}
