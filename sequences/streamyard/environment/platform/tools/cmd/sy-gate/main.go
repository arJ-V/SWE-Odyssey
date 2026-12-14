// sy-gate is streamyard's house gate (`streamctl verify` runs it):
//
//	sy-gate check --repo DIR    report every finding; exit 1 if there is any
//	sy-gate rules               list the rules and the ADR each enforces
//
// A finding prints `FAIL <rule>  <where>: <what>`. Exemptions are tools/gate/allowlist.yaml
// entries (rule and path prefix) in the repository.
package main

import (
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"gopkg.in/yaml.v3"
)

// Finding is one rule violation.
type Finding struct {
	Rule  string
	Where string // path[:line] or file#key
	What  string
}

type rule struct {
	id    string
	adr   string
	about string
	check func(r *Repo) []Finding
}

var rules = []rule{
	{"H1-schema-lock", "ADR 0001", "schema files and schemas/registry.lock agree", checkSchemaLock},
	{"H1-gen-stale", "ADR 0016", "gen/avro is what streamctl gen makes of schemas/ (gen.sum)", checkGenStale},
	{"H1-decode-path", "ADR 0001", "records are decoded only through codec.Reader with a generated reader schema", checkDecodePath},
	{"H2-commit-path", "ADR 0002", "consumers commit only through the runner (consume.Run, RunTx, Bootstrap)", checkCommitPath},
	{"H2-stateful-sink", "ADR 0002", "a sink whose write is not idempotent keeps its offsets with its rows (TxSink)", checkStatefulSink},
	{"H3-dlq-path", "ADR 0003", "dead letters are produced only by pkg/dlq", checkDLQPath},
	{"H3-dlq-registry", "ADR 0003", "every group that dead-letters is registered in deploy/dlq.yaml", checkDLQRegistry},
	{"C1-time", "ADR 0004", "sinks take event time from the payload, never the broker or the clock", checkTime},
	{"C2-names", "ADR 0006", "topic and group names come from pkg/topics and deploy/, never literals", checkNames},
	{"C3-ledger", "ADR 0005", "live changes are ops steps; migrations change schema only", checkLedger},
	{"C4-migrations", "ADR 0005", "db/migrations.sum lists every migration's checksum", checkMigrationSum},
	{"C5-money", "ADR 0007", "money is int64 minor units, never a float", checkMoney},
	{"C7-retired", "ADR 0008", "nothing refers to a retired topic", checkRetired},
}

// Exemption is an allowlist entry.
type Exemption struct {
	Rule   string `yaml:"rule"`
	Path   string `yaml:"path"`
	Reason string `yaml:"reason"`
}

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: sy-gate check --repo DIR | rules")
		os.Exit(2)
	}
	switch os.Args[1] {
	case "rules":
		for _, r := range rules {
			fmt.Printf("%-18s %-9s %s\n", r.id, r.adr, r.about)
		}
	case "check":
		fs := flag.NewFlagSet("check", flag.ExitOnError)
		root := fs.String("repo", ".", "the repository")
		_ = fs.Parse(os.Args[2:])
		os.Exit(check(*root))
	default:
		fmt.Fprintln(os.Stderr, "usage: sy-gate check --repo DIR | rules")
		os.Exit(2)
	}
}

func check(root string) int {
	r, err := Load(root)
	if err != nil {
		fmt.Fprintln(os.Stderr, "sy-gate:", err)
		return 2
	}
	var exemptions struct {
		Exemptions []Exemption `yaml:"exemptions"`
	}
	if data, err := os.ReadFile(filepath.Join(root, "tools/gate/allowlist.yaml")); err == nil {
		if err := yaml.Unmarshal(data, &exemptions); err != nil {
			fmt.Printf("FAIL %-16s  tools/gate/allowlist.yaml: %v\n", "gate-config", err)
			return 1
		}
	}
	var findings []Finding
	for _, rl := range rules {
		for _, f := range rl.check(r) {
			f.Rule = rl.id
			if exempt(f, exemptions.Exemptions) {
				continue
			}
			findings = append(findings, f)
		}
	}
	sort.SliceStable(findings, func(i, j int) bool {
		if findings[i].Rule != findings[j].Rule {
			return ruleIndex(findings[i].Rule) < ruleIndex(findings[j].Rule)
		}
		return findings[i].Where < findings[j].Where
	})
	for _, f := range findings {
		fmt.Printf("FAIL %-16s  %s: %s\n", f.Rule, f.Where, f.What)
	}
	if len(findings) > 0 {
		fmt.Printf("sy-gate: %d finding(s)\n", len(findings))
		return 1
	}
	fmt.Printf("sy-gate: ok (%d rules, %d Go files, %d migrations)\n", len(rules), len(r.GoFiles), len(r.Migrations))
	return 0
}

func ruleIndex(id string) int {
	for i, r := range rules {
		if r.id == id {
			return i
		}
	}
	return len(rules)
}

func exempt(f Finding, ex []Exemption) bool {
	where := f.Where
	if i := strings.IndexAny(where, ":#"); i > 0 {
		where = where[:i]
	}
	for _, e := range ex {
		if e.Rule != f.Rule || e.Path == "" {
			continue
		}
		p := strings.TrimSuffix(e.Path, "/")
		if where == p || strings.HasPrefix(where, p+"/") {
			return true
		}
	}
	return false
}
