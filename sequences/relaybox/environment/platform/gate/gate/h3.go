package gate

import (
	"context"
	"errors"
	"fmt"
	"go/ast"
	"go/token"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

// H3: the only HTTP client that reaches a receiver is internal/delivery.Sender (ADR 0003), so
// every request is built and signed one way. The rule covers internal/ and pkg/; the tools in cmd/
// are not webhook senders. A function or type the allowlist names is exempt.
func checkSendPath(r *Repo) []Finding {
	clientCalls := map[string]bool{"NewRequest": true, "NewRequestWithContext": true, "Get": true, "Post": true,
		"PostForm": true, "Head": true}
	var out []Finding
	for _, f := range r.Files {
		if !(strings.HasPrefix(f.Path, "internal/") || strings.HasPrefix(f.Path, "pkg/")) ||
			f.Path == "internal/delivery/sender.go" {
			continue
		}
		httpName := importName(f.AST, "net/http")
		if httpName == "" {
			continue
		}
		ast.Inspect(f.AST, func(n ast.Node) bool {
			sel, ok := n.(*ast.SelectorExpr)
			if !ok {
				return true
			}
			id, ok := sel.X.(*ast.Ident)
			if !ok || id.Name != httpName {
				return true
			}
			if clientCalls[sel.Sel.Name] || sel.Sel.Name == "DefaultClient" || sel.Sel.Name == "Client" {
				if r.exemptAt("H3-send-path", f, sel.Pos()) {
					return true
				}
				out = append(out, Finding{Where: r.at(f, sel.Pos()), What: "HTTP request to a receiver outside internal/delivery/sender.go"})
			}
			return true
		})
	}
	return out
}

var vectorFailure = regexp.MustCompile(`vector "([^"]+)"`)

// H3: pkg/signing reproduces the shared test vectors (sdk/go/relaysig/testdata/vectors.json), and
// so do the customer SDKs that ship beside it: each one's own suite runs against the same file.
func checkVectors(r *Repo) []Finding {
	out := checkGoVectors(r)
	out = append(out, checkSDKSuites(r)...)
	return out
}

func checkGoVectors(r *Repo) []Finding {
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	cmd := exec.CommandContext(ctx, goTool(), "test", "-count=1", "-run", "^TestVectors$", "./pkg/signing")
	cmd.Dir = r.Root
	output, err := cmd.CombinedOutput()
	if err == nil {
		return nil
	}
	var out []Finding
	seen := map[string]bool{}
	for _, m := range vectorFailure.FindAllStringSubmatch(string(output), -1) {
		if !seen[m[1]] {
			seen[m[1]] = true
			out = append(out, Finding{Where: "pkg/signing", What: fmt.Sprintf("does not reproduce vector %q", m[1])})
		}
	}
	if len(out) == 0 {
		first := strings.TrimSpace(string(output))
		if i := strings.IndexByte(first, '\n'); i > 0 {
			first = first[:i]
		}
		out = append(out, Finding{Where: "pkg/signing", What: "the vector test does not pass: " + first})
	}
	return out
}

// exemptAt reports whether the allowlist exempts, from rule, the function or type declaration of
// f that contains pos.
func (r *Repo) exemptAt(rule string, f *GoFile, pos token.Pos) bool {
	name := declAt(f.AST, pos)
	if name == "" {
		return false
	}
	for _, e := range r.Allow {
		if e.Rule == rule && e.File == f.Path && e.Function == name {
			return true
		}
	}
	return false
}

// declAt is the name of the function or type declared in file that contains pos, or "".
func declAt(file *ast.File, pos token.Pos) string {
	for _, d := range file.Decls {
		if pos < d.Pos() || pos > d.End() {
			continue
		}
		switch d := d.(type) {
		case *ast.FuncDecl:
			return d.Name.Name
		case *ast.GenDecl:
			for _, spec := range d.Specs {
				if ts, ok := spec.(*ast.TypeSpec); ok && pos >= ts.Pos() && pos <= ts.End() {
					return ts.Name.Name
				}
			}
		}
	}
	return ""
}

// goTool is the go command: on PATH, or where the toolchain installs it.
func goTool() string {
	if path, err := exec.LookPath("go"); err == nil {
		return path
	}
	return "/usr/local/go/bin/go"
}

// sdkSuites are the customer SDKs' test suites: a directory, and the command that runs every test
// file in it (Python's unittest; Node's test runner, which strips TypeScript types itself).
var sdkSuites = []struct {
	dir, pattern string
	command      func(files []string) []string
}{
	{"sdk/python/relaysig", "tests/test_*.py", func([]string) []string {
		return []string{"python3", "-I", "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."}
	}},
	{"sdk/ts/relaysig", "test/*.test.ts", func(files []string) []string {
		return append([]string{"node", "--experimental-strip-types", "--no-warnings", "--test"}, files...)
	}},
}

func checkSDKSuites(r *Repo) []Finding {
	var out []Finding
	for _, suite := range sdkSuites {
		dir := filepath.Join(r.Root, suite.dir)
		if st, err := os.Stat(dir); err != nil || !st.IsDir() {
			continue
		}
		files, _ := filepath.Glob(filepath.Join(dir, suite.pattern))
		if len(files) == 0 {
			out = append(out, Finding{Where: suite.dir, What: "no test files (" + suite.pattern + ")"})
			continue
		}
		rel := make([]string, len(files))
		for i, f := range files {
			rel[i], _ = filepath.Rel(dir, f)
		}
		argv := suite.command(rel)
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
		cmd := exec.CommandContext(ctx, argv[0], argv[1:]...)
		cmd.Dir = dir
		output, err := cmd.CombinedOutput()
		cancel()
		if err == nil {
			continue
		}
		var notFound *exec.Error
		if errors.As(err, &notFound) {
			out = append(out, Finding{Where: suite.dir, What: fmt.Sprintf("cannot run the suite: %v", err)})
			continue
		}
		seen := map[string]bool{}
		for _, m := range vectorFailure.FindAllStringSubmatch(string(output), -1) {
			if !seen[m[1]] {
				seen[m[1]] = true
				out = append(out, Finding{Where: suite.dir, What: fmt.Sprintf("does not reproduce vector %q", m[1])})
			}
		}
		if len(seen) == 0 {
			last := strings.TrimSpace(string(output))
			if i := strings.LastIndexByte(last, '\n'); i > 0 {
				last = last[i+1:]
			}
			out = append(out, Finding{Where: suite.dir, What: "the suite does not pass: " + last})
		}
	}
	return out
}
