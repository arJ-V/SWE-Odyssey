package gate

import (
	"go/ast"
	"go/token"
	"regexp"
	"strconv"
	"strings"
)

var (
	readsDeliveries = regexp.MustCompile(`\b(from|join) (relay\.)?deliveries\b`)
	dispatchable    = regexp.MustCompile(`\bstate\s*(=|in|<>|!=|= any)\s*\(?[^)]*'(pending|scheduled|held)'`)
)

// H5: in the system (internal/, pkg/), only internal/dispatch/claim.go selects dispatchable
// deliveries (ADR 0002): what is pending, scheduled or held.
func checkClaimPath(r *Repo) []Finding {
	var out []Finding
	for _, u := range r.sql {
		system := strings.HasPrefix(u.file.Path, "internal/") || strings.HasPrefix(u.file.Path, "pkg/")
		query := strings.HasPrefix(u.text, "select") || strings.HasPrefix(u.text, "with")
		if !system || !query || u.file.Path == "internal/dispatch/claim.go" {
			continue
		}
		if readsDeliveries.MatchString(u.text) && dispatchable.MatchString(u.text) {
			out = append(out, Finding{Where: r.at(u.file, u.pos),
				What: "query selects dispatchable deliveries outside internal/dispatch/claim.go"})
		}
	}
	return out
}

// H5: every function that publishes a delivery job also appends its dispatch_log entry (ADR 0002:
// the log is the record of what was handed to a worker).
func checkDispatchLog(r *Repo) []Finding {
	var out []Finding
	for _, s := range r.scopes {
		if s.node != s.decl {
			continue // whole declarations, closures included
		}
		var publish token.Pos
		ast.Inspect(s.body, func(n ast.Node) bool {
			switch n := n.(type) {
			case *ast.CallExpr:
				if pkg, name := callName(n); pkg == "natsx" && name == "DeliverSubject" && publish == token.NoPos {
					publish = n.Pos()
				}
			case *ast.BasicLit:
				// pkg/natsx names the subjects; it publishes nothing.
				if strings.HasPrefix(s.file.Path, "pkg/natsx/") {
					return true
				}
				if v, err := strconv.Unquote(n.Value); err == nil && strings.HasPrefix(v, "relay.deliver.") && publish == token.NoPos {
					publish = n.Pos()
				}
			}
			return true
		})
		if publish == token.NoPos {
			continue
		}
		logged := false
		for _, u := range r.sql {
			if u.file == s.file && s.body.Pos() <= u.pos && u.pos < s.body.End() &&
				strings.Contains(u.text, "insert into dispatch_log") {
				logged = true
			}
		}
		if !logged {
			out = append(out, Finding{Where: r.at(s.file, publish), What: "delivery job published without a dispatch_log entry"})
		}
	}
	return out
}
