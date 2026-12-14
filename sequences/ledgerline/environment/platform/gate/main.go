// ledger-gate: the verify gate of the ledgerline repository.
//
//	ledger-gate check [--repo DIR] [--json] [--rule ID ...]   check a repository against the house rules
//	ledger-gate rules                                         list the rules, one line each
//
// The gate reads the repository only (no AWS calls). Its settings are the repository's
// gate/config.yaml (registered writers, exemptions, money and event settings); the rules
// themselves are stated in the repository's ADRs. A finding names the rule that was broken and
// the file (or registry entry) that broke it:  FAIL <rule>  <where>: <what>
package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"path/filepath"
)

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: ledger-gate check [--repo DIR] [--json] [--rule ID ...] | ledger-gate rules")
		os.Exit(2)
	}
	switch os.Args[1] {
	case "rules":
		for _, r := range allRules {
			fmt.Printf("%-18s %s\n", r.id, r.summary)
		}
	case "check":
		os.Exit(check(os.Args[2:]))
	default:
		fmt.Fprintf(os.Stderr, "ledger-gate: unknown command %q\n", os.Args[1])
		os.Exit(2)
	}
}

type multi []string

func (m *multi) String() string     { return fmt.Sprint(*m) }
func (m *multi) Set(v string) error { *m = append(*m, v); return nil }

func check(argv []string) int {
	fs := flag.NewFlagSet("check", flag.ContinueOnError)
	repo := fs.String("repo", ".", "repository root")
	asJSON := fs.Bool("json", false, "print findings as JSON")
	var only multi
	fs.Var(&only, "rule", "run only this rule (repeatable)")
	if err := fs.Parse(argv); err != nil {
		return 2
	}
	root, _ := filepath.Abs(*repo)
	view := loadRepo(root)
	var findings []finding
	var ran []string
	if view.cfgErr != nil {
		findings = append(findings, finding{"gate", "gate/config.yaml", fmt.Sprintf("cannot be read: %v", view.cfgErr)})
	}
	for _, r := range allRules {
		if len(only) > 0 && !contains(only, r.id) {
			continue
		}
		ran = append(ran, r.id)
		if view.cfgErr == nil {
			findings = append(findings, r.check(view)...)
		}
	}
	if *asJSON {
		if findings == nil {
			findings = []finding{}
		}
		out, _ := json.MarshalIndent(map[string]any{"rules": ran, "findings": findings}, "", " ")
		fmt.Println(string(out))
	} else {
		for _, f := range findings {
			fmt.Printf("FAIL %s  %s: %s\n", f.Rule, f.Where, f.What)
		}
		fmt.Fprintf(os.Stderr, "ledger-gate: %d rule(s), %d finding(s)\n", len(ran), len(findings))
	}
	if len(findings) > 0 {
		return 1
	}
	return 0
}

func contains(list []string, v string) bool {
	for _, x := range list {
		if x == v {
			return true
		}
	}
	return false
}
