package metrics

// Reading a scrape back: ParseText reads the text format (what TextHandler writes, and
// what any other exporter writes) into families, so a test or a tool can ask what a process
// exposes without a Prometheus server. Samples of a histogram (_bucket, _sum, _count) join their
// family when a TYPE line declared it; a sample without a TYPE line makes an untyped family of
// its own name. Timestamps after the value are read and dropped.

import (
	"bufio"
	"fmt"
	"io"
	"math"
	"strings"
)

// ParseText reads a scrape.
func ParseText(r io.Reader) ([]Family, error) {
	sc := bufio.NewScanner(r)
	sc.Buffer(make([]byte, 64*1024), 4*1024*1024)
	var (
		fams  []Family
		index = map[string]int{} // family name -> position in fams
	)
	family := func(name string) *Family {
		if i, ok := index[name]; ok {
			return &fams[i]
		}
		index[name] = len(fams)
		fams = append(fams, Family{Name: name, Type: Untyped})
		return &fams[len(fams)-1]
	}
	for n := 1; sc.Scan(); n++ {
		line := strings.TrimSpace(sc.Text())
		if line == "" {
			continue
		}
		if strings.HasPrefix(line, "#") {
			fields := strings.SplitN(strings.TrimSpace(line[1:]), " ", 3)
			if len(fields) < 2 || (fields[0] != "HELP" && fields[0] != "TYPE") {
				continue // a comment
			}
			name := fields[1]
			if !validName(name) {
				return nil, fmt.Errorf("metrics: line %d: bad metric name %q", n, name)
			}
			rest := ""
			if len(fields) == 3 {
				rest = fields[2]
			}
			f := family(name)
			if fields[0] == "HELP" {
				f.Help = unescapeHelp(rest)
				continue
			}
			switch Type(rest) {
			case Counter, Gauge, Histogram, Untyped:
				f.Type = Type(rest)
			default:
				return nil, fmt.Errorf("metrics: line %d: unknown type %q for %s", n, rest, name)
			}
			continue
		}
		s, err := parseSample(line)
		if err != nil {
			return nil, fmt.Errorf("metrics: line %d: %w", n, err)
		}
		owner := s.Name
		for _, suffix := range []string{"_bucket", "_sum", "_count"} {
			base := strings.TrimSuffix(s.Name, suffix)
			if base == s.Name {
				continue
			}
			if i, ok := index[base]; ok && fams[i].Type == Histogram {
				owner = base
			}
		}
		f := family(owner)
		f.Samples = append(f.Samples, s)
	}
	if err := sc.Err(); err != nil {
		return nil, err
	}
	return fams, nil
}

func validName(s string) bool {
	if s == "" {
		return false
	}
	for i, r := range s {
		ok := r == '_' || r == ':' || (r >= 'a' && r <= 'z') || (r >= 'A' && r <= 'Z') || (i > 0 && r >= '0' && r <= '9')
		if !ok {
			return false
		}
	}
	return true
}

func validLabelName(s string) bool {
	return validName(s) && !strings.Contains(s, ":")
}

// parseSample reads `name{a="x",b="y"} value [timestamp]`.
func parseSample(line string) (Sample, error) {
	var s Sample
	i := strings.IndexAny(line, "{ \t")
	if i < 0 {
		return s, fmt.Errorf("sample %q has no value", line)
	}
	s.Name = line[:i]
	if !validName(s.Name) {
		return s, fmt.Errorf("bad metric name %q", s.Name)
	}
	rest := line[i:]
	if strings.HasPrefix(rest, "{") {
		labels, after, err := parseLabels(rest[1:])
		if err != nil {
			return s, fmt.Errorf("%s: %w", s.Name, err)
		}
		s.Labels, rest = labels, after
	}
	fields := strings.Fields(rest)
	if len(fields) == 0 || len(fields) > 2 {
		return s, fmt.Errorf("%s: want a value and an optional timestamp, got %q", s.Name, strings.TrimSpace(rest))
	}
	v, err := ParseValue(fields[0])
	if err != nil {
		return s, fmt.Errorf("%s: value %q: %w", s.Name, fields[0], err)
	}
	s.Value = v
	return s, nil
}

// parseLabels reads labels up to the closing brace and returns what follows it.
func parseLabels(s string) ([]Label, string, error) {
	var out []Label
	seen := map[string]bool{}
	for {
		s = strings.TrimLeft(s, " \t")
		if strings.HasPrefix(s, "}") {
			return out, s[1:], nil
		}
		eq := strings.IndexByte(s, '=')
		if eq < 0 {
			return nil, "", fmt.Errorf("label without '=' in %q", s)
		}
		name := strings.TrimSpace(s[:eq])
		if !validLabelName(name) {
			return nil, "", fmt.Errorf("bad label name %q", name)
		}
		if seen[name] {
			return nil, "", fmt.Errorf("label %s given twice", name)
		}
		seen[name] = true
		s = strings.TrimLeft(s[eq+1:], " \t")
		if !strings.HasPrefix(s, `"`) {
			return nil, "", fmt.Errorf("label %s: value is not quoted", name)
		}
		end, value, err := quoted(s)
		if err != nil {
			return nil, "", fmt.Errorf("label %s: %w", name, err)
		}
		out = append(out, Label{Name: name, Value: value})
		s = strings.TrimLeft(s[end:], " \t")
		switch {
		case strings.HasPrefix(s, ","):
			s = s[1:]
		case strings.HasPrefix(s, "}"):
		default:
			return nil, "", fmt.Errorf("label %s: want ',' or '}' after the value", name)
		}
	}
}

// quoted reads a double-quoted, escaped string at the start of s; end is the index after it.
func quoted(s string) (end int, value string, err error) {
	var b strings.Builder
	for i := 1; i < len(s); i++ {
		switch c := s[i]; c {
		case '"':
			return i + 1, b.String(), nil
		case '\\':
			if i+1 >= len(s) {
				return 0, "", fmt.Errorf("unfinished escape")
			}
			i++
			switch s[i] {
			case 'n':
				b.WriteByte('\n')
			case '\\', '"':
				b.WriteByte(s[i])
			default:
				b.WriteByte('\\')
				b.WriteByte(s[i])
			}
		default:
			b.WriteByte(c)
		}
	}
	return 0, "", fmt.Errorf("unterminated quoted value")
}

// unescapeHelp undoes escapeHelp.
func unescapeHelp(s string) string {
	return strings.NewReplacer(`\\`, `\`, `\n`, "\n").Replace(s)
}

// Find returns the family of a name, or nil.
func Find(fams []Family, name string) *Family {
	for i := range fams {
		if fams[i].Name == name {
			return &fams[i]
		}
	}
	return nil
}

// Value returns the value of the first sample named name whose labels include every given
// label (name, value, name, value, ...), and whether there was one.
func Value(fams []Family, name string, labels ...string) (float64, bool) {
	if len(labels)%2 != 0 {
		panic("metrics: Value wants label names and values in pairs")
	}
	for _, f := range fams {
		for _, s := range f.Samples {
			if s.Name != name {
				continue
			}
			match := true
			for i := 0; i < len(labels); i += 2 {
				if s.Label(labels[i]) != labels[i+1] {
					match = false
					break
				}
			}
			if match {
				return s.Value, true
			}
		}
	}
	return math.NaN(), false
}
