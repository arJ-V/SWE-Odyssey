package gate

import (
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"gopkg.in/yaml.v3"

	"relaygate/protolint"
)

// Repo is the tree under check.
type Repo struct {
	Root     string
	Fset     *token.FileSet
	Files    []*GoFile
	Internal map[string]bool          // db/internal_tables.yaml
	Sealed   map[string][]string      // db/sealed.yaml: table -> sealed columns
	Kinds    map[string]bool          // api/events/kinds.yaml
	Allow    []Exemption              // tools/gate/allowlist.yaml
	Registry map[string]RegistryEntry // api/rpc_registry.yaml

	sql     []sqlUse
	scopes  []*scope
	ruleIDs map[string]bool
	api     *protolint.API
	apiErr  error
	loaded  bool
}

// GoFile is one parsed Go file (not a test).
type GoFile struct {
	Path string // repository-relative, with slashes
	AST  *ast.File
}

// Exemption is one entry of tools/gate/allowlist.yaml.
type Exemption struct {
	Rule     string `yaml:"rule"`
	File     string `yaml:"file"`
	Function string `yaml:"function"`
	Reason   string `yaml:"reason"`
}

// RegistryEntry is one rpc of api/rpc_registry.yaml.
type RegistryEntry struct {
	Scope          string `yaml:"scope"`
	Idempotent     bool   `yaml:"idempotent"`
	SealedResponse bool   `yaml:"sealed_response"`
}

// Load parses the tree's Go code and registries.
func Load(root string) (*Repo, error) {
	r := &Repo{Root: root, Fset: token.NewFileSet(), Internal: map[string]bool{}, Sealed: map[string][]string{},
		Kinds: map[string]bool{}}
	for _, dir := range []string{"cmd", "internal", "pkg"} {
		err := filepath.WalkDir(filepath.Join(root, dir), func(path string, d fs.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if d.IsDir() || !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
				return nil
			}
			f, err := parser.ParseFile(r.Fset, path, nil, parser.ParseComments|parser.SkipObjectResolution)
			if err != nil {
				return fmt.Errorf("cannot parse %v", err)
			}
			rel, _ := filepath.Rel(root, path)
			r.Files = append(r.Files, &GoFile{Path: filepath.ToSlash(rel), AST: f})
			return nil
		})
		if err != nil {
			return nil, err
		}
	}
	var internal struct {
		Internal []string `yaml:"internal"`
	}
	if err := readYAML(root, "db/internal_tables.yaml", &internal); err != nil {
		return nil, err
	}
	for _, t := range internal.Internal {
		r.Internal[t] = true
	}
	var sealed struct {
		Sealed []struct {
			Table  string `yaml:"table"`
			Column string `yaml:"column"`
		} `yaml:"sealed"`
	}
	if err := readYAML(root, "db/sealed.yaml", &sealed); err != nil {
		return nil, err
	}
	for _, s := range sealed.Sealed {
		r.Sealed[s.Table] = append(r.Sealed[s.Table], s.Column)
	}
	var kinds struct {
		Kinds []struct {
			Kind string `yaml:"kind"`
		} `yaml:"kinds"`
	}
	if err := readYAML(root, "api/events/kinds.yaml", &kinds); err != nil {
		return nil, err
	}
	for _, k := range kinds.Kinds {
		r.Kinds[k.Kind] = true
	}
	var allow struct {
		Exemptions []Exemption `yaml:"exemptions"`
	}
	if err := readYAML(root, "tools/gate/allowlist.yaml", &allow); err != nil {
		return nil, err
	}
	r.Allow = allow.Exemptions
	var registry struct {
		RPCs map[string]RegistryEntry `yaml:"rpcs"`
	}
	if err := readYAML(root, "api/rpc_registry.yaml", &registry); err != nil {
		return nil, err
	}
	r.Registry = registry.RPCs
	r.index()
	return r, nil
}

func readYAML(root, rel string, out any) error {
	raw, err := os.ReadFile(filepath.Join(root, rel))
	if err != nil {
		return err
	}
	if err := yaml.Unmarshal(raw, out); err != nil {
		return fmt.Errorf("%s: %w", rel, err)
	}
	return nil
}

// API is the compiled protos (protoc), loaded once.
func (r *Repo) API() (*protolint.API, error) {
	if !r.loaded {
		r.api, r.apiErr = protolint.Load(r.Root)
		r.loaded = true
	}
	return r.api, r.apiErr
}

func (r *Repo) line(pos token.Pos) int { return r.Fset.Position(pos).Line }

func (r *Repo) at(f *GoFile, pos token.Pos) string { return fmt.Sprintf("%s:%d", f.Path, r.line(pos)) }

// --- functions -------------------------------------------------------------------------------

// scope is a function: a declaration, or a function literal inside one.
type scope struct {
	file   *GoFile
	node   ast.Node
	decl   *ast.FuncDecl
	call   *ast.CallExpr // a literal passed to a call: that call
	params *ast.FieldList
	body   *ast.BlockStmt
}

func (s *scope) name() string { return s.decl.Name.Name }

// sqlUse is a string that holds SQL, in a function.
type sqlUse struct {
	file  *GoFile
	pos   token.Pos
	text  string // lower-case, comments removed, whitespace collapsed; non-literal parts as " ? "
	call  *ast.CallExpr
	arg   int // the SQL's index in call.Args
	scope *scope
}

var sqlStart = regexp.MustCompile(`^\s*(select|insert|update|delete|with)\b`)

func (r *Repo) index() {
	for _, f := range r.Files {
		var stack []ast.Node
		consumed := map[ast.Node]bool{}
		ast.Inspect(f.AST, func(n ast.Node) bool {
			if n == nil {
				stack = stack[:len(stack)-1]
				return true
			}
			parent := ast.Node(nil)
			if len(stack) > 0 {
				parent = stack[len(stack)-1]
			}
			stack = append(stack, n)
			switch n := n.(type) {
			case *ast.FuncDecl:
				if n.Body != nil {
					r.scopes = append(r.scopes, &scope{file: f, node: n, decl: n, params: n.Type.Params, body: n.Body})
				}
			case *ast.FuncLit:
				s := &scope{file: f, node: n, decl: enclosingDecl(stack), params: n.Type.Params, body: n.Body}
				if call, ok := parent.(*ast.CallExpr); ok {
					s.call = call
				}
				if s.decl != nil {
					r.scopes = append(r.scopes, s)
				}
			case *ast.BinaryExpr, *ast.BasicLit:
				if consumed[n] {
					return true
				}
				text, ok := stringText(n, consumed)
				if !ok {
					return true
				}
				norm := normalizeSQL(text)
				if !sqlStart.MatchString(norm) {
					return true
				}
				use := sqlUse{file: f, pos: n.Pos(), text: norm}
				if call, ok := parent.(*ast.CallExpr); ok {
					for i, a := range call.Args {
						if a == n {
							use.call, use.arg = call, i
						}
					}
				}
				r.sql = append(r.sql, use)
			}
			return true
		})
	}
	for i := range r.sql {
		r.sql[i].scope = r.innermost(r.sql[i].file, r.sql[i].pos)
	}
}

func enclosingDecl(stack []ast.Node) *ast.FuncDecl {
	for i := len(stack) - 1; i >= 0; i-- {
		if d, ok := stack[i].(*ast.FuncDecl); ok {
			return d
		}
	}
	return nil
}

// innermost is the innermost function of f containing pos.
func (r *Repo) innermost(f *GoFile, pos token.Pos) *scope {
	var best *scope
	for _, s := range r.scopes {
		if s.file == f && s.node.Pos() <= pos && pos < s.node.End() {
			if best == nil || s.node.Pos() >= best.node.Pos() {
				best = s
			}
		}
	}
	return best
}

// stringText is the text of a string literal, or of a + chain with at least one literal (the
// other operands become " ? ").
func stringText(n ast.Node, consumed map[ast.Node]bool) (string, bool) {
	switch n := n.(type) {
	case *ast.BasicLit:
		if n.Kind != token.STRING {
			return "", false
		}
		s, err := strconv.Unquote(n.Value)
		if err != nil {
			return "", false
		}
		consumed[n] = true
		return s, true
	case *ast.BinaryExpr:
		if n.Op != token.ADD {
			return "", false
		}
		left, lok := stringText(n.X, consumed)
		right, rok := stringText(n.Y, consumed)
		if !lok && !rok {
			return "", false
		}
		if !lok {
			left = " ? "
		}
		if !rok {
			right = " ? "
		}
		consumed[n] = true
		return left + right, true
	case *ast.ParenExpr:
		return stringText(n.X, consumed)
	}
	return "", false
}

var (
	lineComment  = regexp.MustCompile(`--[^\n]*`)
	blockComment = regexp.MustCompile(`(?s)/\*.*?\*/`)
	spaces       = regexp.MustCompile(`\s+`)
)

func normalizeSQL(s string) string {
	s = blockComment.ReplaceAllString(lineComment.ReplaceAllString(s, " "), " ")
	return strings.TrimSpace(spaces.ReplaceAllString(strings.ToLower(s), " "))
}

// sqlWrite is a write a statement makes.
type sqlWrite struct{ Op, Table string }

var (
	insertRe = regexp.MustCompile(`\binsert into ([a-z_][a-z0-9_.]*)`)
	updateRe = regexp.MustCompile(`\bupdate ([a-z_][a-z0-9_.]*)`)
	deleteRe = regexp.MustCompile(`\bdelete from ([a-z_][a-z0-9_.]*)`)
)

func tableName(s string) string { return strings.TrimPrefix(s, "relay.") }

// sqlWrites lists the INSERT, UPDATE and DELETE targets of normalized SQL.
func sqlWrites(text string) []sqlWrite {
	var out []sqlWrite
	for _, m := range insertRe.FindAllStringSubmatch(text, -1) {
		out = append(out, sqlWrite{"INSERT", tableName(m[1])})
	}
	for _, loc := range updateRe.FindAllStringSubmatchIndex(text, -1) {
		before := strings.TrimSpace(text[:loc[0]])
		target := text[loc[2]:loc[3]]
		// Not a write: ON CONFLICT ... DO UPDATE SET (the insert's own row), and row locks
		// (FOR UPDATE, FOR NO KEY UPDATE).
		if target == "set" || strings.HasSuffix(before, "for") || strings.HasSuffix(before, "no key") {
			continue
		}
		out = append(out, sqlWrite{"UPDATE", tableName(target)})
	}
	for _, m := range deleteRe.FindAllStringSubmatch(text, -1) {
		out = append(out, sqlWrite{"DELETE", tableName(m[1])})
	}
	return out
}

// callName is the name a call uses: ("store", "InTx") for store.InTx(...), ("tx", "Emit") for
// tx.Emit(...), ("", "f") for f(...).
func callName(call *ast.CallExpr) (string, string) {
	switch fn := call.Fun.(type) {
	case *ast.SelectorExpr:
		if id, ok := fn.X.(*ast.Ident); ok {
			return id.Name, fn.Sel.Name
		}
		return "", fn.Sel.Name
	case *ast.Ident:
		return "", fn.Name
	}
	return "", ""
}

// calls lists the calls in a function's own body (not in function literals inside it, unless
// deep).
func calls(body ast.Node, deep bool) []*ast.CallExpr {
	var out []*ast.CallExpr
	ast.Inspect(body, func(n ast.Node) bool {
		if lit, ok := n.(*ast.FuncLit); ok && !deep && lit != body {
			return false
		}
		if call, ok := n.(*ast.CallExpr); ok {
			out = append(out, call)
		}
		return true
	})
	return out
}

// inTransaction reports whether a function runs in a store transaction: a literal passed to
// InTx, or a function that takes a *store.Tx.
func inTransaction(s *scope) bool {
	if s.call != nil {
		if _, name := callName(s.call); name == "InTx" {
			return true
		}
	}
	if s.params == nil {
		return false
	}
	for _, p := range s.params.List {
		t := p.Type
		if star, ok := t.(*ast.StarExpr); ok {
			t = star.X
		}
		switch t := t.(type) {
		case *ast.Ident:
			if t.Name == "Tx" {
				return true
			}
		case *ast.SelectorExpr:
			if id, ok := t.X.(*ast.Ident); ok && id.Name == "store" && t.Sel.Name == "Tx" {
				return true
			}
		}
	}
	return false
}

// exempt reports whether the allowlist exempts a function of a file from a rule.
func (r *Repo) exempt(rule, file string, s *scope) bool {
	for _, e := range r.Allow {
		if e.Rule == rule && e.File == file && s != nil && s.decl != nil && e.Function == s.name() {
			return true
		}
	}
	return false
}

// importName is the name a file uses for an import path, or "".
func importName(f *ast.File, path string) string {
	for _, imp := range f.Imports {
		if p, _ := strconv.Unquote(imp.Path.Value); p == path {
			if imp.Name != nil {
				return imp.Name.Name
			}
			return path[strings.LastIndex(path, "/")+1:]
		}
	}
	return ""
}

// stringsAssigned lists the string literals assigned to an identifier in a function.
func stringsAssigned(body ast.Node, name string) []string {
	var out []string
	ast.Inspect(body, func(n ast.Node) bool {
		if as, ok := n.(*ast.AssignStmt); ok {
			for i, lhs := range as.Lhs {
				if id, ok := lhs.(*ast.Ident); ok && id.Name == name && i < len(as.Rhs) {
					if lit, ok := as.Rhs[i].(*ast.BasicLit); ok && lit.Kind == token.STRING {
						s, _ := strconv.Unquote(lit.Value)
						out = append(out, s)
					}
				}
			}
		}
		return true
	})
	return out
}

// GenSum is api/gen.sum as `relayctl gen` writes it for the tree as it is: the sha256 of every
// source and of everything generated from it.
func GenSum(root string) (string, error) {
	var b strings.Builder
	b.WriteString("# Written by `relayctl gen`: the sha256 of each source and of what was generated from it.\n")
	b.WriteString("# `relayctl verify` (H2-gen-stale, H4-breaker-gen) checks the tree against it.\n")
	lines, err := genSumLines(root)
	if err != nil {
		return "", err
	}
	for _, l := range lines {
		b.WriteString(l + "\n")
	}
	return b.String(), nil
}

func genSumLines(root string) ([]string, error) {
	var lines []string
	add := func(kind, pattern string) error {
		paths, err := filepath.Glob(filepath.Join(root, pattern))
		if err != nil {
			return err
		}
		sort.Strings(paths)
		for _, p := range paths {
			raw, err := os.ReadFile(p)
			if err != nil {
				return err
			}
			rel, _ := filepath.Rel(root, p)
			lines = append(lines, fmt.Sprintf("%s %s %s", kind, filepath.ToSlash(rel), sha256Hex(raw)))
		}
		return nil
	}
	for _, step := range [][2]string{{"source", "api/relay/v1/*.proto"}, {"gen", "gen/relay/v1/*.go"},
		{"source", "internal/breaker/machine.yaml"}, {"gen", "internal/breaker/table_gen.go"}} {
		if err := add(step[0], step[1]); err != nil {
			return nil, err
		}
	}
	return lines, nil
}
