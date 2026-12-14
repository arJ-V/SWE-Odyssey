package registry

// The compatibility report of the repository's own contracts, offline. The registry checks each
// new version against the one before when the release registers it (CheckSchemas); this checks the
// files in schemas/ the same way before anything is deployed, so a version the registry would
// refuse fails in review and in `go test`, with the reasons spelled out:
//
//   - every version of an owned subject is FULL compatible with the version before it (ADR 0001
//     rule 3): the new reader reads the old writer and the old reader reads the new writer;
//   - an enum gains a symbol only when the version before already gives that enum a default
//     (rule 5): the old reader's only way to read the new symbol is its default;
// The verdicts and their reasons are hamba/avro's resolution rules (the codec's), so a version
// this report accepts also decodes in codec.Reader; the registry's own check is the final word at
// deploy.

import (
	"fmt"
	"io"
	"sort"
	"strings"

	"github.com/hamba/avro/v2"
)

// Levels a subject's history can be checked at.
const (
	LevelFull           = "FULL"
	LevelFullTransitive = "FULL_TRANSITIVE"
	LevelBackward       = "BACKWARD"
	LevelForward        = "FORWARD"
)

// HistoryFinding is one way a version breaks its subject's history.
type HistoryFinding struct {
	Subject string
	From    int // the earlier version (0 for a parse error)
	To      int
	Rule    string // FULL, BACKWARD, FORWARD, enum-default (ADR 0001 rule 5) or parse
	Detail  string
}

func (f HistoryFinding) String() string {
	if f.From == 0 {
		return fmt.Sprintf("%s v%d: %s: %s", f.Subject, f.To, f.Rule, f.Detail)
	}
	return fmt.Sprintf("%s v%d -> v%d: %s: %s", f.Subject, f.From, f.To, f.Rule, f.Detail)
}

// CheckHistory checks every owned subject of the repository at root at FULL, and returns the
// findings sorted by subject and version, with the subjects' versions for a report.
func CheckHistory(root string) (map[string][]LocalVersion, []HistoryFinding, error) {
	subjects, err := LocalSubjects(root)
	if err != nil {
		return nil, nil, err
	}
	var out []HistoryFinding
	for name, versions := range subjects {
		out = append(out, CheckVersions(name, versions, LevelFull)...)
	}
	sort.SliceStable(out, func(i, j int) bool {
		if out[i].Subject != out[j].Subject {
			return out[i].Subject < out[j].Subject
		}
		return out[i].To < out[j].To
	})
	return subjects, out, nil
}

// CheckVersions checks a subject's versions (in order) at a level: FULL and BACKWARD/FORWARD
// against the version before, FULL_TRANSITIVE against every earlier one. The enum rule is checked
// at every level that includes forward reading (FULL, FULL_TRANSITIVE, FORWARD).
func CheckVersions(subject string, versions []LocalVersion, level string) []HistoryFinding {
	var out []HistoryFinding
	parsed := make([]avro.Schema, len(versions))
	for i, v := range versions {
		s, err := avro.ParseWithCache(v.Text, "", &avro.SchemaCache{})
		if err != nil {
			out = append(out, HistoryFinding{subject, 0, v.Version, "parse", err.Error()})
			continue
		}
		parsed[i] = s
	}
	backward := level != LevelForward
	forward := level != LevelBackward
	for i := 1; i < len(versions); i++ {
		if parsed[i] == nil {
			continue
		}
		earlier := []int{i - 1}
		if level == LevelFullTransitive {
			earlier = earlier[:0]
			for j := 0; j < i; j++ {
				earlier = append(earlier, j)
			}
		}
		for _, j := range earlier {
			if parsed[j] == nil {
				continue
			}
			old, cur := parsed[j], parsed[i]
			from, to := versions[j].Version, versions[i].Version
			rule := level
			if level == LevelFullTransitive {
				rule = LevelFull
			}
			if backward {
				if err := avro.NewSchemaCompatibility().Compatible(cur, old); err != nil {
					out = append(out, HistoryFinding{subject, from, to, ruleName(rule, "backward"),
						fmt.Sprintf("v%d cannot read v%d's data: %s", to, from, err)})
				}
			}
			if forward {
				if err := avro.NewSchemaCompatibility().Compatible(old, cur); err != nil {
					out = append(out, HistoryFinding{subject, from, to, ruleName(rule, "forward"),
						fmt.Sprintf("v%d's readers cannot read v%d's data: %s", from, to, err)})
				}
				if j == i-1 {
					for _, d := range enumDefaults(old, cur) {
						out = append(out, HistoryFinding{subject, from, to, "enum-default", d})
					}
				}
			}
		}
	}
	return out
}

func ruleName(level, direction string) string {
	if level == LevelFull {
		return "FULL (" + direction + ")"
	}
	return level
}

// enumDefaults applies ADR 0001 rule 5 to two consecutive versions: every enum of cur that has a
// symbol old's enum of the same name lacks needs old's enum to have a default.
func enumDefaults(old, cur avro.Schema) []string {
	before := map[string]*avro.EnumSchema{}
	collectEnums(old, before, map[string]bool{})
	after := map[string]*avro.EnumSchema{}
	collectEnums(cur, after, map[string]bool{})
	names := make([]string, 0, len(after))
	for n := range after {
		names = append(names, n)
	}
	sort.Strings(names)
	var out []string
	for _, n := range names {
		prev, ok := before[n]
		if !ok {
			continue
		}
		have := map[string]bool{}
		for _, s := range prev.Symbols() {
			have[s] = true
		}
		var added []string
		for _, s := range after[n].Symbols() {
			if !have[s] {
				added = append(added, s)
			}
		}
		if len(added) > 0 && prev.Default() == "" {
			out = append(out, fmt.Sprintf("enum %s gains %s, but the version before gives %s no default: first a version that adds the default, then one that adds the symbol (ADR 0001 rule 5)",
				n, strings.Join(added, ", "), n))
		}
	}
	return out
}

func collectEnums(s avro.Schema, into map[string]*avro.EnumSchema, seen map[string]bool) {
	switch t := s.(type) {
	case *avro.RefSchema:
		collectEnums(t.Schema(), into, seen)
	case *avro.EnumSchema:
		into[t.FullName()] = t
	case *avro.RecordSchema:
		if seen[t.FullName()] {
			return
		}
		seen[t.FullName()] = true
		for _, f := range t.Fields() {
			collectEnums(f.Type(), into, seen)
		}
	case *avro.ArraySchema:
		collectEnums(t.Items(), into, seen)
	case *avro.MapSchema:
		collectEnums(t.Values(), into, seen)
	case *avro.UnionSchema:
		for _, u := range t.Types() {
			collectEnums(u, into, seen)
		}
	}
}

// WriteHistoryReport writes one line per subject (its versions and verdict) and the findings
// under it.
func WriteHistoryReport(w io.Writer, subjects map[string][]LocalVersion, findings []HistoryFinding) error {
	names := make([]string, 0, len(subjects))
	for n := range subjects {
		names = append(names, n)
	}
	sort.Strings(names)
	by := map[string][]HistoryFinding{}
	for _, f := range findings {
		by[f.Subject] = append(by[f.Subject], f)
	}
	var b strings.Builder
	for _, n := range names {
		vs := subjects[n]
		span := "no versions"
		if len(vs) > 0 {
			span = fmt.Sprintf("v1-v%d", vs[len(vs)-1].Version)
			if len(vs) == 1 {
				span = "v1"
			}
		}
		verdict := "FULL ok"
		if len(by[n]) > 0 {
			verdict = fmt.Sprintf("%d problem(s)", len(by[n]))
		}
		fmt.Fprintf(&b, "%-28s %-8s %s\n", n, span, verdict)
		for _, f := range by[n] {
			fmt.Fprintf(&b, "  %s\n", f)
		}
	}
	_, err := io.WriteString(w, b.String())
	return err
}
