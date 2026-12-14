package main

import (
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"

	"gopkg.in/yaml.v3"
)

// GoFile is a parsed Go file of the repository.
type GoFile struct {
	Path    string // relative, slash-separated
	Dir     string // its package directory
	Fset    *token.FileSet
	AST     *ast.File
	Imports map[string]string // local name -> import path
	Test    bool
}

// Repo is what the rules look at.
type Repo struct {
	Root       string
	GoFiles    []*GoFile
	Migrations map[string]string // file name -> content
	Topics     struct {
		Topics []struct {
			Name    string `yaml:"name"`
			Managed *bool  `yaml:"managed"`
			Owner   string `yaml:"owner"`
		} `yaml:"topics"`
		Retired []struct {
			Name string `yaml:"name"`
		} `yaml:"retired"`
	}
	Services struct {
		Services []struct {
			Name   string   `yaml:"name"`
			Cmd    string   `yaml:"cmd"`
			Group  string   `yaml:"group"`
			Topics []string `yaml:"topics"`
			DLQ    bool     `yaml:"dlq"`
		} `yaml:"services"`
	}
	DLQ struct {
		Topics []struct {
			Group   string `yaml:"group"`
			Retired bool   `yaml:"retired"`
		} `yaml:"topics"`
	}
	Ops []opStep
}

type opStep struct {
	File  string
	Kind  string `yaml:"kind"`
	Topic string `yaml:"topic"`
	Phase string `yaml:"phase"`
	Desc  string `yaml:"description"`
	Err   error
}

// Load reads and parses the repository.
func Load(root string) (*Repo, error) {
	r := &Repo{Root: root, Migrations: map[string]string{}}
	err := filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		rel, _ := filepath.Rel(root, path)
		rel = filepath.ToSlash(rel)
		if d.IsDir() {
			switch rel {
			case ".git", "build", "var", "node_modules":
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(rel, ".go") {
			return nil
		}
		fset := token.NewFileSet()
		f, err := parser.ParseFile(fset, path, nil, parser.ParseComments)
		if err != nil {
			return err
		}
		gf := &GoFile{Path: rel, Dir: filepath.ToSlash(filepath.Dir(rel)), Fset: fset, AST: f, Imports: map[string]string{},
			Test: strings.HasSuffix(rel, "_test.go")}
		for _, imp := range f.Imports {
			p, _ := strconv.Unquote(imp.Path.Value)
			name := p[strings.LastIndex(p, "/")+1:]
			if strings.HasPrefix(p, "github.com/hamba/avro") {
				name = "avro"
			}
			if imp.Name != nil {
				name = imp.Name.Name
			}
			gf.Imports[name] = p
		}
		r.GoFiles = append(r.GoFiles, gf)
		return nil
	})
	if err != nil {
		return nil, err
	}
	sort.Slice(r.GoFiles, func(i, j int) bool { return r.GoFiles[i].Path < r.GoFiles[j].Path })
	entries, _ := os.ReadDir(filepath.Join(root, "db/migrations"))
	for _, e := range entries {
		if strings.HasSuffix(e.Name(), ".sql") {
			data, err := os.ReadFile(filepath.Join(root, "db/migrations", e.Name()))
			if err != nil {
				return nil, err
			}
			r.Migrations[e.Name()] = string(data)
		}
	}
	readYAML := func(rel string, v any) {
		if data, err := os.ReadFile(filepath.Join(root, rel)); err == nil {
			_ = yaml.Unmarshal(data, v)
		}
	}
	readYAML("topics/topics.yaml", &r.Topics)
	readYAML("deploy/services.yaml", &r.Services)
	readYAML("deploy/dlq.yaml", &r.DLQ)
	opEntries, _ := os.ReadDir(filepath.Join(root, "deploy/ops"))
	for _, e := range opEntries {
		if !strings.HasSuffix(e.Name(), ".yaml") {
			continue
		}
		s := opStep{File: "deploy/ops/" + e.Name()}
		data, err := os.ReadFile(filepath.Join(root, "deploy/ops", e.Name()))
		if err == nil {
			err = yaml.Unmarshal(data, &s)
		}
		s.Err = err
		r.Ops = append(r.Ops, s)
	}
	return r, nil
}

// pos renders a node's position.
func (f *GoFile) pos(n ast.Node) string {
	return f.Path + ":" + strconv.Itoa(f.Fset.Position(n.Pos()).Line)
}

// selector returns (package name, selected name) of pkg.Name expressions.
func selector(e ast.Expr) (string, string, bool) {
	se, ok := e.(*ast.SelectorExpr)
	if !ok {
		return "", "", false
	}
	id, ok := se.X.(*ast.Ident)
	if !ok {
		return "", "", false
	}
	return id.Name, se.Sel.Name, true
}

// calls visits every call expression whose function is pkg.Name of an import path.
func (f *GoFile) calls(importPath string, fn func(call *ast.CallExpr, name string)) {
	ast.Inspect(f.AST, func(n ast.Node) bool {
		call, ok := n.(*ast.CallExpr)
		if !ok {
			return true
		}
		fun := call.Fun
		if ix, ok := fun.(*ast.IndexExpr); ok {
			fun = ix.X
		}
		if ix, ok := fun.(*ast.IndexListExpr); ok {
			fun = ix.X
		}
		if pkg, name, ok := selector(fun); ok && f.Imports[pkg] == importPath {
			fn(call, name)
		}
		return true
	})
}

// methodCalls visits every call x.Name(...) whatever x is.
func (f *GoFile) methodCalls(names map[string]bool, fn func(call *ast.CallExpr, name string)) {
	ast.Inspect(f.AST, func(n ast.Node) bool {
		call, ok := n.(*ast.CallExpr)
		if !ok {
			return true
		}
		if se, ok := call.Fun.(*ast.SelectorExpr); ok && names[se.Sel.Name] {
			fn(call, se.Sel.Name)
		}
		return true
	})
}

// strings visits every string literal.
func (f *GoFile) strings(fn func(lit *ast.BasicLit, value string)) {
	ast.Inspect(f.AST, func(n ast.Node) bool {
		if lit, ok := n.(*ast.BasicLit); ok && lit.Kind == token.STRING {
			if v, err := strconv.Unquote(lit.Value); err == nil {
				fn(lit, v)
			}
		}
		return true
	})
}

func under(path string, prefixes ...string) bool {
	for _, p := range prefixes {
		if path == p || strings.HasPrefix(path, p+"/") {
			return true
		}
	}
	return false
}

// internalImports returns the streamyard/... packages a file imports, as directories.
func (f *GoFile) internalImports() []string {
	var out []string
	for _, p := range f.Imports {
		if strings.HasPrefix(p, "streamyard/") {
			out = append(out, strings.TrimPrefix(p, "streamyard/"))
		}
	}
	sort.Strings(out)
	return out
}

func (r *Repo) filesIn(dir string) []*GoFile {
	var out []*GoFile
	for _, f := range r.GoFiles {
		if f.Dir == dir && !f.Test {
			out = append(out, f)
		}
	}
	return out
}
