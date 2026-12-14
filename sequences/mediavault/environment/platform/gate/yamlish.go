package main

// A reader for the YAML subset of the repository's registries and gate/config.yaml: block
// mappings and lists, one-line flow collections, plain and quoted scalars, comments. The same
// subset the repository's profiles and gate/config.yaml use.

import (
	"fmt"
	"regexp"
	"strconv"
	"strings"
)

var (
	yInt   = regexp.MustCompile(`^[-+]?\d+$`)
	yFloat = regexp.MustCompile(`^[-+]?(\d+\.\d*|\.\d+)$`)
	yKey   = regexp.MustCompile(`^[A-Za-z0-9_.\-/]+$`)
)

type yLine struct {
	indent int
	text   string
	number int
}

type yamlError struct {
	line int
	msg  string
}

func (e *yamlError) Error() string { return fmt.Sprintf("line %d: %s", e.line, e.msg) }

// Map keys are kept as strings; integer keys are written in decimal.
type ymap = map[string]any

func yamlLoad(text string) (value any, err error) {
	defer func() {
		if r := recover(); r != nil {
			if ye, ok := r.(*yamlError); ok {
				err = ye
				return
			}
			panic(r)
		}
	}()
	lines := yLines(text)
	if len(lines) == 0 {
		return nil, nil
	}
	v, index := yBlock(lines, 0, lines[0].indent)
	if index != len(lines) {
		panic(&yamlError{lines[index].number, "unexpected content (check the indentation)"})
	}
	return v, nil
}

func yStripComment(raw string) string {
	var quote rune
	for i, c := range raw {
		if quote != 0 {
			if c == quote {
				quote = 0
			}
		} else if c == '\'' || c == '"' {
			quote = c
		} else if c == '#' && (i == 0 || raw[i-1] == ' ' || raw[i-1] == '\t') {
			return raw[:i]
		}
	}
	return raw
}

func yLines(text string) []yLine {
	var out []yLine
	for i, raw := range strings.Split(strings.ReplaceAll(text, "\r\n", "\n"), "\n") {
		number := i + 1
		trimmed := strings.TrimSpace(raw)
		if trimmed == "---" || trimmed == "..." {
			if len(out) > 0 {
				panic(&yamlError{number, "several documents in one file are not supported"})
			}
			continue
		}
		body := strings.TrimRight(yStripComment(raw), " \t")
		if strings.TrimSpace(body) == "" {
			continue
		}
		lead := body[:len(body)-len(strings.TrimLeft(body, " \t"))]
		if strings.Contains(lead, "\t") {
			panic(&yamlError{number, "tabs are not allowed in indentation"})
		}
		out = append(out, yLine{len(body) - len(strings.TrimLeft(body, " ")), strings.TrimSpace(body), number})
	}
	return out
}

func yIsItem(text string) bool { return text == "-" || strings.HasPrefix(text, "- ") }

func yKeySplit(text string, number int) (string, string, bool) {
	var quote byte
	depth := 0
	for i := 0; i < len(text); i++ {
		c := text[i]
		switch {
		case quote != 0:
			if c == quote {
				quote = 0
			}
		case c == '\'' || c == '"':
			quote = c
		case c == '{' || c == '[':
			depth++
		case c == '}' || c == ']':
			depth--
		case c == ':' && depth == 0 && (i+1 == len(text) || text[i+1] == ' '):
			key := strings.TrimSpace(text[:i])
			if len(key) >= 2 && key[0] == key[len(key)-1] && (key[0] == '\'' || key[0] == '"') {
				key = key[1 : len(key)-1]
			} else if !yKey.MatchString(key) {
				panic(&yamlError{number, fmt.Sprintf("unsupported mapping key %q", key)})
			}
			return key, strings.TrimSpace(text[i+1:]), true
		}
	}
	return "", "", false
}

func yBlock(lines []yLine, index, indent int) (any, int) {
	if yIsItem(lines[index].text) {
		return ySequence(lines, index, indent)
	}
	return yMapping(lines, index, indent)
}

func yMapping(lines []yLine, index, indent int) (any, int) {
	out := ymap{}
	for index < len(lines) {
		l := lines[index]
		if l.indent < indent {
			break
		}
		if l.indent > indent {
			panic(&yamlError{l.number, "unexpected indentation"})
		}
		if yIsItem(l.text) {
			panic(&yamlError{l.number, "list item where a mapping key was expected"})
		}
		key, rest, ok := yKeySplit(l.text, l.number)
		if !ok {
			panic(&yamlError{l.number, fmt.Sprintf("expected 'key: value', found %q", l.text)})
		}
		if _, dup := out[key]; dup {
			panic(&yamlError{l.number, fmt.Sprintf("duplicate key %q", key)})
		}
		index++
		if rest != "" {
			out[key] = yInline(rest, l.number)
		} else if index < len(lines) && (lines[index].indent > indent || (lines[index].indent == indent && yIsItem(lines[index].text))) {
			out[key], index = yBlock(lines, index, lines[index].indent)
		} else {
			out[key] = nil
		}
	}
	return out, index
}

func ySequence(lines []yLine, index, indent int) (any, int) {
	out := []any{}
	for index < len(lines) {
		l := lines[index]
		if l.indent < indent || (l.indent == indent && !yIsItem(l.text)) {
			break
		}
		if l.indent > indent {
			panic(&yamlError{l.number, "unexpected indentation"})
		}
		rest := strings.TrimSpace(l.text[1:])
		if rest == "" {
			index++
			if index < len(lines) && lines[index].indent > indent {
				var v any
				v, index = yBlock(lines, index, lines[index].indent)
				out = append(out, v)
			} else {
				out = append(out, nil)
			}
			continue
		}
		if yIsItem(rest) {
			panic(&yamlError{l.number, "a list written on the dash line of another list is not supported"})
		}
		if !strings.ContainsRune("{['\"", rune(rest[0])) {
			if _, _, ok := yKeySplit(rest, l.number); ok {
				column := indent + len(l.text) - len(rest)
				lines[index] = yLine{column, rest, l.number}
				var v any
				v, index = yMapping(lines, index, column)
				out = append(out, v)
				continue
			}
		}
		out = append(out, yInline(rest, l.number))
		index++
	}
	return out, index
}

func yInline(text string, number int) any {
	if strings.ContainsRune("|>&*!", rune(text[0])) {
		panic(&yamlError{number, fmt.Sprintf("unsupported YAML syntax %q", text[:1])})
	}
	if text[0] == '{' || text[0] == '[' {
		v, pos := yFlow(text, 0, number)
		if strings.TrimSpace(text[pos:]) != "" {
			panic(&yamlError{number, "unexpected text after a flow collection"})
		}
		return v
	}
	return yScalar(text, number)
}

func ySkip(text string, pos int) int {
	for pos < len(text) && text[pos] == ' ' {
		pos++
	}
	return pos
}

func yFlow(text string, pos, number int) (any, int) {
	opener := text[pos]
	closer := byte(']')
	if opener == '{' {
		closer = '}'
	}
	m := ymap{}
	var l []any
	pos++
	for {
		pos = ySkip(text, pos)
		if pos >= len(text) {
			panic(&yamlError{number, fmt.Sprintf("flow collection is not closed with %q on the same line", string(closer))})
		}
		if text[pos] == closer {
			if opener == '{' {
				return m, pos + 1
			}
			if l == nil {
				l = []any{}
			}
			return l, pos + 1
		}
		if opener == '{' {
			end := pos
			for end < len(text) && !strings.ContainsRune(":,}", rune(text[end])) {
				end++
			}
			if end >= len(text) || text[end] != ':' {
				panic(&yamlError{number, "expected 'key: value' inside { }"})
			}
			key := strings.Trim(strings.TrimSpace(text[pos:end]), "'\"")
			var v any
			v, pos = yFlowValue(text, end+1, number, ",}")
			if _, dup := m[key]; dup {
				panic(&yamlError{number, fmt.Sprintf("duplicate key %q", key)})
			}
			m[key] = v
		} else {
			var v any
			v, pos = yFlowValue(text, pos, number, ",]")
			l = append(l, v)
		}
		pos = ySkip(text, pos)
		if pos < len(text) && text[pos] == ',' {
			pos++
		}
	}
}

func yFlowValue(text string, pos, number int, stops string) (any, int) {
	pos = ySkip(text, pos)
	if pos >= len(text) {
		panic(&yamlError{number, "value missing in a flow collection"})
	}
	if text[pos] == '{' || text[pos] == '[' {
		return yFlow(text, pos, number)
	}
	if text[pos] == '\'' || text[pos] == '"' {
		end := strings.IndexByte(text[pos+1:], text[pos])
		if end < 0 {
			panic(&yamlError{number, "unterminated quoted string"})
		}
		return text[pos+1 : pos+1+end], pos + end + 2
	}
	end := pos
	for end < len(text) && !strings.ContainsRune(stops, rune(text[end])) {
		end++
	}
	return yScalar(strings.TrimSpace(text[pos:end]), number), end
}

func yScalar(text string, number int) any {
	if len(text) >= 2 && text[0] == text[len(text)-1] && (text[0] == '\'' || text[0] == '"') {
		return text[1 : len(text)-1]
	}
	if text[0] == '\'' || text[0] == '"' {
		panic(&yamlError{number, "unterminated quoted string"})
	}
	switch text {
	case "null", "~":
		return nil
	case "true":
		return true
	case "false":
		return false
	}
	if yInt.MatchString(text) {
		n, err := strconv.ParseInt(text, 10, 64)
		if err == nil {
			return n
		}
	}
	if yFloat.MatchString(text) {
		f, err := strconv.ParseFloat(text, 64)
		if err == nil {
			return f
		}
	}
	return text
}

// --- small accessors --------------------------------------------------------------------------

func yGet(v any, path ...string) any {
	for _, key := range path {
		m, ok := v.(ymap)
		if !ok {
			return nil
		}
		v = m[key]
	}
	return v
}

func yString(v any) (string, bool) {
	s, ok := v.(string)
	return s, ok
}

func yStrings(v any) []string {
	var out []string
	if l, ok := v.([]any); ok {
		for _, item := range l {
			if s, ok := item.(string); ok {
				out = append(out, s)
			}
		}
	}
	return out
}
