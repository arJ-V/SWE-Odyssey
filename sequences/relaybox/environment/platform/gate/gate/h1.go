package gate

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"go/ast"
	"go/token"
	"os"
	"path/filepath"
	"strconv"
)

// H1: a write to a table that is not internal (db/internal_tables.yaml) runs in a store
// transaction and records its change in the outbox in that transaction (ADR 0001). The outbox's
// own implementation (internal/store/tx.go) is the mechanism, not a user of it.
func checkOutboxWrite(r *Repo) []Finding {
	var out []Finding
	for _, u := range r.sql {
		if u.file.Path == "internal/store/tx.go" {
			continue
		}
		for _, w := range sqlWrites(u.text) {
			if r.Internal[w.Table] || r.exempt("H1-outbox-write", u.file.Path, u.scope) {
				continue
			}
			where := r.at(u.file, u.pos)
			switch {
			case u.scope == nil || !inTransaction(u.scope):
				out = append(out, Finding{Where: where, What: fmt.Sprintf("%s on %s outside store.InTx", w.Op, w.Table)})
			case !emits(u.scope):
				out = append(out, Finding{Where: where, What: fmt.Sprintf("%s on %s; no Emit in the same transaction", w.Op, w.Table)})
			}
		}
	}
	return out
}

func emits(s *scope) bool {
	for _, c := range calls(s.body, false) {
		if _, name := callName(c); name == "Emit" {
			return true
		}
	}
	return false
}

// H1: every kind a transaction emits is registered in api/events/kinds.yaml.
func checkKindRegistry(r *Repo) []Finding {
	var out []Finding
	for _, s := range r.scopes {
		for _, c := range calls(s.body, false) {
			if _, name := callName(c); name != "Emit" || len(c.Args) < 2 {
				continue
			}
			var kinds []string
			switch k := c.Args[1].(type) {
			case *ast.BasicLit:
				if k.Kind == token.STRING {
					v, _ := strconv.Unquote(k.Value)
					kinds = []string{v}
				}
			case *ast.Ident:
				kinds = stringsAssigned(s.body, k.Name)
			}
			if len(kinds) == 0 {
				out = append(out, Finding{Where: r.at(s.file, c.Pos()), What: "Emit of a kind that is not a string constant"})
			}
			for _, kind := range kinds {
				if !r.Kinds[kind] {
					out = append(out, Finding{Where: r.at(s.file, c.Pos()),
						What: fmt.Sprintf("Emit of kind %q, not in api/events/kinds.yaml", kind)})
				}
			}
		}
	}
	return out
}

// H1: every exemption names a rule, and a file and function that exist.
func checkAllowlist(r *Repo) []Finding {
	known := r.ruleIDs
	var out []Finding
	for _, e := range r.Allow {
		where := "tools/gate/allowlist.yaml#" + e.File
		switch {
		case !known[e.Rule]:
			out = append(out, Finding{Where: where, What: fmt.Sprintf("exemption from unknown rule %q", e.Rule)})
		case e.Reason == "":
			out = append(out, Finding{Where: where, What: "exemption without a reason"})
		default:
			if _, err := os.Stat(filepath.Join(r.Root, e.File)); err != nil {
				out = append(out, Finding{Where: where, What: "exemption names a file that does not exist"})
				continue
			}
			found := false
			for _, f := range r.Files {
				if f.Path != e.File {
					continue
				}
				for _, d := range f.AST.Decls {
					if fn, ok := d.(*ast.FuncDecl); ok && fn.Name.Name == e.Function {
						found = true
					}
					if gd, ok := d.(*ast.GenDecl); ok {
						for _, spec := range gd.Specs {
							if ts, ok := spec.(*ast.TypeSpec); ok && ts.Name.Name == e.Function {
								found = true
							}
						}
					}
				}
			}
			if !found {
				out = append(out, Finding{Where: where, What: fmt.Sprintf("exemption names a function %q that does not exist", e.Function)})
			}
		}
	}
	return out
}

func sha256Hex(raw []byte) string {
	sum := sha256.Sum256(raw)
	return hex.EncodeToString(sum[:])
}
