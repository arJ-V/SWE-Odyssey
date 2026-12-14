package main

// A Python tokenizer and the expression helpers the rules need. The rules look at tokens, not a
// full syntax tree: names, attribute chains, string and number literals, calls with their argument
// spans, and binary operators with operand spans that follow Python's precedence for the
// arithmetic operators.

import (
	"strings"
	"unicode"
)

type tokKind int

const (
	tName tokKind = iota
	tNumber
	tString
	tOp
	tNewline
)

type token struct {
	kind  tokKind
	text  string // NAME/OP/NUMBER text; for STRING the decoded value (best effort)
	line  int
	fstr  bool // an f-string (its value is not a constant)
	depth int  // bracket depth before this token
}

var threeOps = []string{"**=", "//=", ">>=", "<<=", "..."}
var twoOps = []string{"==", "!=", "<=", ">=", "//", "**", "->", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", ":=", "<<", ">>", "@="}

func tokenize(src string) []token {
	var out []token
	line := 1
	depth := 0
	i := 0
	n := len(src)
	emitNewline := func() {
		if len(out) > 0 && out[len(out)-1].kind != tNewline {
			out = append(out, token{kind: tNewline, line: line, depth: depth})
		}
	}
	for i < n {
		c := src[i]
		switch {
		case c == '\n':
			if depth == 0 {
				emitNewline()
			}
			line++
			i++
		case c == '\\' && i+1 < n && src[i+1] == '\n':
			line++
			i += 2
		case c == ' ' || c == '\t' || c == '\r' || c == '\f':
			i++
		case c == '#':
			for i < n && src[i] != '\n' {
				i++
			}
		case isIdentStart(c):
			j := i
			for j < n && isIdentPart(src[j]) {
				j++
			}
			word := src[i:j]
			if j < n && (src[j] == '\'' || src[j] == '"') && isStringPrefix(word) {
				value, end, lines := readString(src, j)
				out = append(out, token{kind: tString, text: value, line: line, fstr: strings.ContainsAny(strings.ToLower(word), "f"), depth: depth})
				line += lines
				i = end
				continue
			}
			out = append(out, token{kind: tName, text: word, line: line, depth: depth})
			i = j
		case c >= '0' && c <= '9' || (c == '.' && i+1 < n && src[i+1] >= '0' && src[i+1] <= '9'):
			j := i
			for j < n && (isIdentPart(src[j]) || src[j] == '.' || ((src[j] == '+' || src[j] == '-') && (src[j-1] == 'e' || src[j-1] == 'E') && !strings.HasPrefix(strings.ToLower(src[i:j]), "0x"))) {
				j++
			}
			out = append(out, token{kind: tNumber, text: src[i:j], line: line, depth: depth})
			i = j
		case c == '\'' || c == '"':
			value, end, lines := readString(src, i)
			out = append(out, token{kind: tString, text: value, line: line, depth: depth})
			line += lines
			i = end
		default:
			op := ""
			for _, candidate := range threeOps {
				if strings.HasPrefix(src[i:], candidate) {
					op = candidate
					break
				}
			}
			if op == "" {
				for _, candidate := range twoOps {
					if strings.HasPrefix(src[i:], candidate) {
						op = candidate
						break
					}
				}
			}
			if op == "" {
				op = string(c)
			}
			if op == "(" || op == "[" || op == "{" {
				out = append(out, token{kind: tOp, text: op, line: line, depth: depth})
				depth++
			} else if op == ")" || op == "]" || op == "}" {
				if depth > 0 {
					depth--
				}
				out = append(out, token{kind: tOp, text: op, line: line, depth: depth})
			} else {
				out = append(out, token{kind: tOp, text: op, line: line, depth: depth})
			}
			i += len(op)
		}
	}
	emitNewline()
	return out
}

func isIdentStart(c byte) bool { return c == '_' || unicode.IsLetter(rune(c)) || c >= 0x80 }
func isIdentPart(c byte) bool  { return isIdentStart(c) || (c >= '0' && c <= '9') }

func isStringPrefix(word string) bool {
	switch strings.ToLower(word) {
	case "r", "b", "u", "f", "br", "rb", "fr", "rf":
		return true
	}
	return false
}

// readString reads a string literal starting at the quote; returns its value, the index after it
// and the number of newlines inside.
func readString(src string, i int) (string, int, int) {
	quote := src[i]
	triple := strings.HasPrefix(src[i:], strings.Repeat(string(quote), 3))
	j := i + 1
	if triple {
		j = i + 3
	}
	var b strings.Builder
	lines := 0
	for j < len(src) {
		c := src[j]
		if c == '\\' && j+1 < len(src) {
			next := src[j+1]
			if next == '\n' {
				lines++
			} else {
				switch next {
				case 'n':
					b.WriteByte('\n')
				case 't':
					b.WriteByte('\t')
				default:
					b.WriteByte(next)
				}
			}
			j += 2
			continue
		}
		if triple {
			if strings.HasPrefix(src[j:], strings.Repeat(string(quote), 3)) {
				return b.String(), j + 3, lines
			}
		} else if c == quote {
			return b.String(), j + 1, lines
		} else if c == '\n' {
			return b.String(), j, lines
		}
		if c == '\n' {
			lines++
		}
		b.WriteByte(c)
		j++
	}
	return b.String(), j, lines
}

// --- helpers over token slices ---------------------------------------------------------------

func isOp(t token, ops ...string) bool {
	if t.kind != tOp {
		return false
	}
	for _, op := range ops {
		if t.text == op {
			return true
		}
	}
	return false
}

func isName(t token, names ...string) bool {
	if t.kind != tName {
		return false
	}
	for _, name := range names {
		if t.text == name {
			return true
		}
	}
	return false
}

// matching returns the index of the bracket that closes the one at i.
func matching(toks []token, i int) int {
	open := toks[i].text
	close := map[string]string{"(": ")", "[": "]", "{": "}"}[open]
	level := 0
	for j := i; j < len(toks); j++ {
		if isOp(toks[j], "(", "[", "{") {
			level++
		} else if isOp(toks[j], ")", "]", "}") {
			level--
			if level == 0 {
				if toks[j].text == close {
					return j
				}
				return j
			}
		}
	}
	return len(toks) - 1
}

// opening returns the index of the bracket that opens the one closed at i.
func opening(toks []token, i int) int {
	level := 0
	for j := i; j >= 0; j-- {
		if isOp(toks[j], ")", "]", "}") {
			level++
		} else if isOp(toks[j], "(", "[", "{") {
			level--
			if level == 0 {
				return j
			}
		}
	}
	return 0
}

// callName returns "owner.attr" or "name" for a call whose "(" is at i (the dotted chain right
// before it, last two parts).
func callName(toks []token, i int) string {
	if i == 0 || toks[i-1].kind != tName {
		return ""
	}
	name := toks[i-1].text
	if i >= 3 && isOp(toks[i-2], ".") && toks[i-3].kind == tName {
		return toks[i-3].text + "." + name
	}
	if i >= 2 && isOp(toks[i-2], ".") {
		return "." + name
	}
	return name
}

// args splits the argument span of a call (between the brackets at open and close) on top-level commas.
func args(toks []token, open, close int) [][2]int {
	var out [][2]int
	start := open + 1
	level := 0
	for j := open + 1; j < close; j++ {
		if isOp(toks[j], "(", "[", "{") {
			level++
		} else if isOp(toks[j], ")", "]", "}") {
			level--
		} else if level == 0 && isOp(toks[j], ",") {
			if j > start {
				out = append(out, [2]int{start, j})
			}
			start = j + 1
		}
	}
	if close > start {
		out = append(out, [2]int{start, close})
	}
	return out
}

// singleString: the value of a span that is exactly one non-f string literal (or adjacent ones).
func singleString(toks []token, span [2]int) (string, bool) {
	if span[1] <= span[0] {
		return "", false
	}
	var b strings.Builder
	for j := span[0]; j < span[1]; j++ {
		if toks[j].kind != tString || toks[j].fstr {
			return "", false
		}
		b.WriteString(toks[j].text)
	}
	return b.String(), true
}

// stringElements: the string elements of a tuple/list/set literal span, or the keys of a dict literal.
func stringElements(toks []token, span [2]int) ([]string, bool) {
	a, b := span[0], span[1]
	if b <= a {
		return nil, false
	}
	isBracket := isOp(toks[a], "(", "[", "{") && matching(toks, a) == b-1
	var parts [][2]int
	dict := false
	if isBracket {
		parts = args(toks, a, b-1)
		dict = toks[a].text == "{"
	} else {
		// a bare tuple: "a", "b"
		parts = args(toks, a-1, b)
	}
	var out []string
	for _, part := range parts {
		if dict {
			level := 0
			for j := part[0]; j < part[1]; j++ {
				if isOp(toks[j], "(", "[", "{") {
					level++
				} else if isOp(toks[j], ")", "]", "}") {
					level--
				} else if level == 0 && isOp(toks[j], ":") {
					if s, ok := singleString(toks, [2]int{part[0], j}); ok {
						out = append(out, s)
					}
					break
				}
			}
			continue
		}
		if s, ok := singleString(toks, part); ok {
			out = append(out, s)
		}
	}
	return out, true
}

// identifiers: names, attribute names and string subscript keys inside a span.
func identifiers(toks []token, span [2]int) []string {
	var out []string
	for j := span[0]; j < span[1] && j < len(toks); j++ {
		t := toks[j]
		if t.kind == tName {
			out = append(out, t.text)
		} else if t.kind == tString && j > 0 && isOp(toks[j-1], "[") && j+1 < len(toks) && isOp(toks[j+1], "]") {
			out = append(out, t.text)
		}
	}
	return out
}

func mentions(toks []token, span [2]int, words map[string]bool) bool {
	for _, id := range identifiers(toks, span) {
		for _, part := range strings.FieldsFunc(strings.ToLower(id), func(r rune) bool {
			return !(r >= 'a' && r <= 'z' || r >= '0' && r <= '9')
		}) {
			if words[part] {
				return true
			}
		}
	}
	return false
}

// --- operands of binary operators --------------------------------------------------------------

var boundaryNames = map[string]bool{"and": true, "or": true, "not": true, "if": true, "else": true, "in": true, "is": true,
	"return": true, "yield": true, "lambda": true, "for": true, "assert": true, "await": true, "del": true, "raise": true,
	"from": true, "import": true, "with": true, "as": true, "elif": true, "while": true, "print": false}

// atomEnd: from the start of an atom (name, literal, bracket), the index after it and its trailers
// (attributes, calls, subscripts).
func atomEnd(toks []token, i int) int {
	if i >= len(toks) {
		return i
	}
	j := i
	switch {
	case isOp(toks[j], "(", "[", "{"):
		j = matching(toks, j) + 1
	case toks[j].kind == tName || toks[j].kind == tNumber:
		j++
	case toks[j].kind == tString:
		for j < len(toks) && toks[j].kind == tString {
			j++
		}
	default:
		return j
	}
	for j < len(toks) {
		if isOp(toks[j], ".") && j+1 < len(toks) && toks[j+1].kind == tName {
			j += 2
		} else if isOp(toks[j], "(", "[") {
			j = matching(toks, j) + 1
		} else {
			break
		}
	}
	return j
}

// atomStart: from the index after an atom, the index where it starts.
func atomStart(toks []token, end int) int {
	j := end - 1
	for j >= 0 {
		if isOp(toks[j], ")", "]", "}") {
			j = opening(toks, j)
			// a call or subscript trailer continues to the left
			if j > 0 && (toks[j-1].kind == tName || isOp(toks[j-1], ")", "]")) && !isOp(toks[j], "{") && !(toks[j-1].kind == tName && boundaryNames[toks[j-1].text]) {
				j--
				continue
			}
			return j
		}
		if toks[j].kind == tName || toks[j].kind == tNumber || toks[j].kind == tString {
			if toks[j].kind == tName && boundaryNames[toks[j].text] {
				return j + 1
			}
			for j > 0 && toks[j].kind == tString && toks[j-1].kind == tString {
				j--
			}
			if j >= 2 && isOp(toks[j-1], ".") {
				j -= 2
				continue
			}
			return j
		}
		return j + 1
	}
	return 0
}

var mulOps = map[string]bool{"*": true, "/": true, "//": true, "%": true, "@": true}
var addOps = map[string]bool{"+": true, "-": true}

// leftOperand: the span of the left operand of the binary operator at i.
func leftOperand(toks []token, i int) [2]int {
	level := map[string]bool{}
	if mulOps[toks[i].text] {
		level = mulOps
	} else {
		level = map[string]bool{"*": true, "/": true, "//": true, "%": true, "@": true, "+": true, "-": true}
	}
	start := atomStart(toks, i)
	for start >= 2 && toks[start-1].kind == tOp && level[toks[start-1].text] {
		prev := start - 1
		// a unary sign is not a binary operator
		if prev == 0 || toks[prev-1].kind == tOp && !isOp(toks[prev-1], ")", "]", "}") {
			break
		}
		start = atomStart(toks, prev)
	}
	for start > 0 && isOp(toks[start-1], "-", "+", "~") && (start-1 == 0 || toks[start-2].kind == tOp && !isOp(toks[start-2], ")", "]", "}")) {
		start--
	}
	return [2]int{start, i}
}

// rightOperand: the span of the right operand of the binary operator at i.
func rightOperand(toks []token, i int) [2]int {
	j := i + 1
	for j < len(toks) && isOp(toks[j], "-", "+", "~") {
		j++
	}
	end := atomEnd(toks, j)
	for end < len(toks) && isOp(toks[end], "**") {
		end = atomEnd(toks, end+1)
	}
	if addOps[toks[i].text] {
		for end < len(toks) && toks[end].kind == tOp && mulOps[toks[end].text] {
			k := end + 1
			for k < len(toks) && isOp(toks[k], "-", "+", "~") {
				k++
			}
			end = atomEnd(toks, k)
		}
	}
	return [2]int{i + 1, end}
}

// isBinary: whether the operator at i is binary (has an operand on its left).
func isBinary(toks []token, i int) bool {
	if i == 0 {
		return false
	}
	p := toks[i-1]
	if p.kind == tName {
		return !boundaryNames[p.text]
	}
	return p.kind == tNumber || p.kind == tString || isOp(p, ")", "]", "}")
}
