package gate

import (
	"fmt"
	"go/ast"
	"go/token"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"gopkg.in/yaml.v3"

)

// --- C1: time (ADR 0007) ---------------------------------------------------------------------------

var (
	hostTime = map[string]bool{"Now": true, "Since": true, "Until": true, "Sleep": true, "After": true,
		"Tick": true, "NewTicker": true, "NewTimer": true, "AfterFunc": true}
	sqlNow = regexp.MustCompile(`\b(now|clock_timestamp|statement_timestamp|transaction_timestamp|timeofday)\s*\(\s*\)|\b(current_timestamp|localtimestamp|current_date|current_time|localtime)\b`)
)

// C1: business time comes from the platform clock and liveness time from clock.Real and
// clock.Pace: no code but pkg/clock reads the host's clock, and no SQL calls now().
func checkClock(r *Repo) []Finding {
	var out []Finding
	for _, f := range r.Files {
		if strings.HasPrefix(f.Path, "pkg/clock/") {
			continue
		}
		name := importName(f.AST, "time")
		if name == "" {
			continue
		}
		ast.Inspect(f.AST, func(n ast.Node) bool {
			if sel, ok := n.(*ast.SelectorExpr); ok {
				if id, ok := sel.X.(*ast.Ident); ok && id.Name == name && hostTime[sel.Sel.Name] {
					out = append(out, Finding{Where: r.at(f, sel.Pos()), What: "time." + sel.Sel.Name + " outside pkg/clock"})
				}
			}
			return true
		})
	}
	for _, u := range r.sql {
		if m := sqlNow.FindString(u.text); m != "" {
			out = append(out, Finding{Where: r.at(u.file, u.pos), What: "SQL uses " + strings.ReplaceAll(m, " ", "")})
		}
	}
	files, _ := filepath.Glob(filepath.Join(r.Root, "db", "migrations", "*.sql"))
	sort.Strings(files)
	for _, path := range files {
		raw, _ := os.ReadFile(path)
		if m := sqlNow.FindString(normalizeSQL(string(raw))); m != "" {
			out = append(out, Finding{Where: "db/migrations/" + filepath.Base(path), What: "SQL uses " + strings.ReplaceAll(m, " ", "")})
		}
	}
	steps, _ := loadOpsSteps(r.Root)
	for _, s := range steps {
		if m := sqlNow.FindString(normalizeSQL(s.SQL)); m != "" {
			out = append(out, Finding{Where: s.Rel, What: "SQL uses " + strings.ReplaceAll(m, " ", "")})
		}
	}
	return out
}

// --- C3: sealed values (ADR 0008) --------------------------------------------------------------------

// C3: a column listed in db/sealed.yaml is written only with a value produced by sealbox.Seal.
func checkSealed(r *Repo) []Finding {
	var out []Finding
	for _, u := range r.sql {
		for _, w := range sqlWrites(u.text) {
			columns := r.Sealed[w.Table]
			if len(columns) == 0 || w.Op == "DELETE" {
				continue
			}
			values := writtenValues(u.text, w)
			for _, col := range columns {
				value, written := values[col]
				if !written || sealedArg(u, value) {
					continue
				}
				out = append(out, Finding{Where: r.at(u.file, u.pos),
					What: fmt.Sprintf("%s.%s written with a value not produced by sealbox.Seal", w.Table, col)})
			}
		}
	}
	return out
}

// writtenValues maps the columns a statement writes to the expressions it writes them with.
func writtenValues(text string, w sqlWrite) map[string]string {
	out := map[string]string{}
	if w.Op == "INSERT" {
		re := regexp.MustCompile(`insert into (relay\.)?` + regexp.QuoteMeta(w.Table) + `\s*\(`)
		loc := re.FindStringIndex(text)
		if loc == nil {
			return out
		}
		cols, rest := balanced(text[loc[1]-1:])
		rest = strings.TrimSpace(rest)
		var values []string
		switch {
		case strings.HasPrefix(rest, "values"):
			v, _ := balanced(strings.TrimSpace(strings.TrimPrefix(rest, "values")))
			values = splitTop(v)
		case strings.HasPrefix(rest, "select"):
			sel := strings.TrimPrefix(rest, "select")
			if i := strings.Index(sel, " from "); i >= 0 {
				sel = sel[:i]
			}
			values = splitTop(sel)
		}
		for i, c := range splitTop(cols) {
			if i < len(values) {
				out[strings.TrimSpace(c)] = strings.TrimSpace(values[i])
			} else {
				out[strings.TrimSpace(c)] = "?"
			}
		}
		return out
	}
	re := regexp.MustCompile(`update (relay\.)?` + regexp.QuoteMeta(w.Table) + `(\s+[a-z_]+)? set (.*?)( where | returning |$)`)
	m := re.FindStringSubmatch(text)
	if m == nil {
		return out
	}
	for _, a := range splitTop(m[3]) {
		if col, value, ok := strings.Cut(a, "="); ok {
			col = strings.TrimSpace(col)
			if i := strings.LastIndex(col, "."); i >= 0 {
				col = col[i+1:]
			}
			out[col] = strings.TrimSpace(value)
		}
	}
	return out
}

// balanced takes "( ... ) rest" and returns the inside of the parentheses and the rest.
func balanced(s string) (string, string) {
	if !strings.HasPrefix(s, "(") {
		return "", s
	}
	depth := 0
	for i, c := range s {
		switch c {
		case '(':
			depth++
		case ')':
			depth--
			if depth == 0 {
				return s[1:i], s[i+1:]
			}
		}
	}
	return s[1:], ""
}

// splitTop splits at commas outside parentheses.
func splitTop(s string) []string {
	var out []string
	depth, start := 0, 0
	for i, c := range s {
		switch c {
		case '(':
			depth++
		case ')':
			depth--
		case ',':
			if depth == 0 {
				out = append(out, s[start:i])
				start = i + 1
			}
		}
	}
	if strings.TrimSpace(s[start:]) != "" {
		out = append(out, s[start:])
	}
	return out
}

var placeholder = regexp.MustCompile(`^\$(\d+)$`)

// sealedArg reports whether a written value is a placeholder bound to sealbox.Seal's result.
func sealedArg(u sqlUse, value string) bool {
	m := placeholder.FindStringSubmatch(value)
	if m == nil || u.call == nil {
		return false
	}
	n, _ := strconv.Atoi(m[1])
	if u.arg+n >= len(u.call.Args) {
		return false
	}
	arg := u.call.Args[u.arg+n]
	if isSealCall(arg) {
		return true
	}
	id, ok := arg.(*ast.Ident)
	if !ok || u.scope == nil {
		return false
	}
	found := false
	ast.Inspect(u.scope.decl.Body, func(n ast.Node) bool {
		as, ok := n.(*ast.AssignStmt)
		if !ok {
			return true
		}
		for i, lhs := range as.Lhs {
			if l, ok := lhs.(*ast.Ident); ok && l.Name == id.Name {
				rhs := as.Rhs[0]
				if len(as.Rhs) == len(as.Lhs) {
					rhs = as.Rhs[i]
				}
				if isSealCall(rhs) {
					found = true
				}
			}
		}
		return true
	})
	return found
}

func isSealCall(e ast.Expr) bool {
	call, ok := e.(*ast.CallExpr)
	if !ok {
		return false
	}
	pkg, name := callName(call)
	return pkg == "sealbox" && name == "Seal"
}

// --- C4: migrations (db/README.md) ---------------------------------------------------------------------

var migrationFile = regexp.MustCompile(`^(\d{4})_[a-z0-9_]+\.sql$`)

// C4: migrations are db/migrations/NNNN_<name>.sql, numbered once each, and never edited once
// recorded in db/migrations.sum.
func checkMigrations(r *Repo) []Finding {
	var out []Finding
	sums := map[string]string{}
	if raw, err := os.ReadFile(filepath.Join(r.Root, "db", "migrations.sum")); err == nil {
		for _, line := range strings.Split(string(raw), "\n") {
			if f := strings.Fields(line); len(f) == 2 && !strings.HasPrefix(line, "#") {
				sums[f[1]] = f[0]
			}
		}
	}
	entries, err := os.ReadDir(filepath.Join(r.Root, "db", "migrations"))
	if err != nil {
		return []Finding{{Where: "db/migrations", What: err.Error()}}
	}
	numbers := map[string][]string{}
	present := map[string]bool{}
	for _, e := range entries {
		name := e.Name()
		present[name] = true
		if m := migrationFile.FindStringSubmatch(name); m != nil {
			numbers[m[1]] = append(numbers[m[1]], name)
		}
	}
	var used []string
	for number := range numbers {
		used = append(used, number)
	}
	sort.Strings(used)
	for _, number := range used {
		names := numbers[number]
		if len(names) < 2 {
			continue
		}
		// The released one is the one db/migrations.sum records; the others reuse its number.
		released := names[0]
		for _, n := range names {
			if _, ok := sums[n]; ok {
				released = n
				break
			}
		}
		for _, n := range names {
			if n != released {
				out = append(out, Finding{Where: "db/migrations/" + n, What: fmt.Sprintf("number %s already used by %s", number, released)})
			}
		}
	}
	for _, e := range entries {
		name, where := e.Name(), "db/migrations/"+e.Name()
		if migrationFile.FindStringSubmatch(name) == nil {
			out = append(out, Finding{Where: where, What: "not named NNNN_<name>.sql"})
			continue
		}
		raw, _ := os.ReadFile(filepath.Join(r.Root, "db", "migrations", name))
		recorded, ok := sums[name]
		switch {
		case !ok:
			out = append(out, Finding{Where: where, What: "not in db/migrations.sum"})
		case recorded != sha256Hex(raw):
			out = append(out, Finding{Where: where, What: "does not match its checksum in db/migrations.sum (a released migration is never edited)"})
		}
	}
	var listed []string
	for name := range sums {
		listed = append(listed, name)
	}
	sort.Strings(listed)
	for _, name := range listed {
		if !present[name] {
			out = append(out, Finding{Where: "db/migrations.sum", What: fmt.Sprintf("lists %s, which does not exist", name)})
		}
	}
	return out
}

// --- C9: the ops ledger (ADR 0009) ---------------------------------------------------------------------

// opsFile is one deploy/ops step as the gate reads it.
type opsFile struct {
	Rel, Number string
	Named       bool
	Kind        string `yaml:"kind"`
	Op          string `yaml:"op"`
	SQL         string `yaml:"sql"`
	Stream      string `yaml:"stream"`
}

var opsFileName = regexp.MustCompile(`^(\d{4})_[a-z0-9_]+\.yaml$`)

func loadOpsSteps(root string) ([]opsFile, error) {
	entries, err := os.ReadDir(filepath.Join(root, "deploy", "ops"))
	if err != nil {
		return nil, err
	}
	var out []opsFile
	for _, e := range entries {
		if e.Name() == "README.md" {
			continue // the ledger's own documentation
		}
		f := opsFile{Rel: "deploy/ops/" + e.Name()}
		if m := opsFileName.FindStringSubmatch(e.Name()); m != nil {
			f.Number, f.Named = m[1], true
		}
		raw, err := os.ReadFile(filepath.Join(root, "deploy", "ops", e.Name()))
		if err == nil {
			_ = yaml.Unmarshal(raw, &f)
		}
		out = append(out, f)
	}
	return out, nil
}

// SQL that is part of the schema itself and may be written by a migration: the transitions the
// delivery state guard allows (migration 0003 and the ones that add a transition).
var schemaData = map[string]bool{"delivery_transitions": true}

var (
	dollarBody = regexp.MustCompile(`(?s)\$([a-z_]*)\$.*?\$([a-z_]*)\$`)
	dmlStart   = regexp.MustCompile(`^(insert into|update|delete from|copy|merge into|truncate)\s+(table\s+)?(only\s+)?([a-z_][a-z0-9_.]*)`)
	dropTable  = regexp.MustCompile(`^drop table\b`)
)

// C9: live changes and row changes are ops steps: a migration writes no rows (but the schema's
// own transition table) and drops no table; a stream leaves only through an ops step; ops steps
// are numbered once each and name a registered op.
func checkOps(r *Repo) []Finding {
	var out []Finding
	steps, err := loadOpsSteps(r.Root)
	if err != nil {
		return []Finding{{Where: "deploy/ops", What: err.Error()}}
	}
	deleting := map[string]bool{}
	for _, s := range steps {
		if s.Kind == "nats.delete_stream" {
			deleting[s.Stream] = true
		}
	}
	var declared, locked struct {
		Streams []struct {
			Name string `yaml:"name"`
		} `yaml:"streams"`
	}
	if err := readYAML(r.Root, "deploy/nats/streams.yaml", &declared); err != nil {
		out = append(out, Finding{Where: "deploy/nats/streams.yaml", What: err.Error()})
	}
	if err := readYAML(r.Root, "deploy/nats/streams.lock", &locked); err != nil {
		out = append(out, Finding{Where: "deploy/nats/streams.lock", What: err.Error()})
	}
	if raw, err := os.ReadFile(filepath.Join(r.Root, "deploy", "nats", "streams.lock")); err == nil &&
		recordedLockSum(string(raw)) != lockSum(string(raw)) {
		out = append(out, Finding{Where: "deploy/nats/streams.lock",
			What: "edited by hand (its sum does not match its content); restore it and write it with relayctl nats lock"})
	}
	inYAML := map[string]bool{}
	for _, s := range declared.Streams {
		inYAML[s.Name] = true
	}
	for _, s := range locked.Streams {
		if !inYAML[s.Name] && !deleting[s.Name] {
			out = append(out, Finding{Where: "deploy/nats/streams.yaml#" + s.Name,
				What: "stream in streams.lock removed with no ops step deleting it"})
		}
	}

	files, _ := filepath.Glob(filepath.Join(r.Root, "db", "migrations", "*.sql"))
	sort.Strings(files)
	for _, path := range files {
		raw, _ := os.ReadFile(path)
		where := "db/migrations/" + filepath.Base(path)
		text := dollarBody.ReplaceAllString(normalizeSQL(string(raw)), " ")
		wrote, dropped := false, false
		for _, stmt := range strings.Split(text, ";") {
			stmt = strings.TrimSpace(stmt)
			if m := dmlStart.FindStringSubmatch(stmt); m != nil && !schemaData[tableName(m[4])] {
				wrote = true
			}
			if strings.HasPrefix(stmt, "with ") && regexp.MustCompile(`\b(insert into|update|delete from)\b`).MatchString(stmt) {
				wrote = true
			}
			if dropTable.MatchString(stmt) {
				dropped = true
			}
		}
		if wrote {
			out = append(out, Finding{Where: where, What: "rows written in a migration"})
		}
		if dropped {
			out = append(out, Finding{Where: where, What: "drops a table (deploy never drops one)"})
		}
	}

	registered := map[string]bool{}
	for _, f := range r.Files {
		if !strings.HasPrefix(f.Path, "internal/ops/") {
			continue
		}
		ast.Inspect(f.AST, func(n ast.Node) bool {
			if call, ok := n.(*ast.CallExpr); ok {
				if _, name := callName(call); name == "Register" && len(call.Args) > 0 {
					if lit, ok := call.Args[0].(*ast.BasicLit); ok && lit.Kind == token.STRING {
						v, _ := strconv.Unquote(lit.Value)
						registered[v] = true
					}
				}
			}
			return true
		})
	}
	numbers := map[string]string{}
	for _, s := range steps {
		if !s.Named {
			out = append(out, Finding{Where: s.Rel, What: "not named NNNN_<name>.yaml"})
			continue
		}
		if other, dup := numbers[s.Number]; dup {
			out = append(out, Finding{Where: s.Rel, What: fmt.Sprintf("number %s already used by %s", s.Number, other)})
		}
		numbers[s.Number] = s.Rel
		switch s.Kind {
		case "sql":
		case "nats.delete_stream":
			if s.Stream == "" {
				out = append(out, Finding{Where: s.Rel, What: "nats.delete_stream step names no stream"})
			}
		case "go":
			if !registered[s.Op] {
				out = append(out, Finding{Where: s.Rel, What: fmt.Sprintf("go op %q is not registered in internal/ops", s.Op)})
			}
		default:
			out = append(out, Finding{Where: s.Rel, What: fmt.Sprintf("unknown kind %q (sql, go or nats.delete_stream)", s.Kind)})
		}
	}
	return out
}
