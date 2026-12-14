// Package gate is relay-gate, which `relayctl verify` runs: the house rules of relaybox, checked on the repository
// alone (no database, no NATS), so it gives the same answer on a laptop, in review and in CI.
//
// Each rule is a pass over the Go code of cmd/, internal/ and pkg/ (syntax trees, in the manner
// of go/analysis) and over the registries it governs. A finding names the rule and the place that
// broke it, as one line:
//
//	FAIL <rule>  <where>: <what>
//
// followed by "verify: N rule(s), M finding(s)" on stderr; the exit status is 1 when there is a
// finding. The rules, by house mechanism (docs/adr):
//
//	H1  outbox and versioned config   H1-outbox-write, H1-kind-registry, H1-allowlist   (ADR 0001)
//	H2  API contract                   H2-proto-compat, H2-gen-stale, H2-rpc-registry,
//	                                   H2-idem-tx, H2-idem-secret                        (ADR 0005)
//	H3  signed deliveries              H3-send-path, H3-vectors                          (ADR 0003)
//	H4  circuit breaker                H4-breaker-gen, H4-breaker-write                  (ADR 0004)
//	H5  fair dispatch                  H5-claim-path, H5-dispatch-log                    (ADR 0002)
//	C1  time                           C1-clock                                          (ADR 0007)
//	C3  sealed values                  C3-sealed                                         (ADR 0008)
//	C4  migrations                     C4-migrations                                     (db/README.md)
//	C9  ops ledger                     C9-ops                                            (ADR 0009)
//
// Exemptions, each with its reason, are in tools/gate/allowlist.yaml.
package gate

import (
	"fmt"
	"io"
)

// Finding is one broken rule.
type Finding struct {
	Rule  string
	Where string // repository-relative file, "file:line" or "file#entry"
	What  string
}

type rule struct {
	id    string
	check func(r *Repo) []Finding
}

var rules = []rule{
	{"H1-outbox-write", checkOutboxWrite},
	{"H1-kind-registry", checkKindRegistry},
	{"H1-allowlist", checkAllowlist},
	{"H1-console-write", checkConsoleWrite},
	{"H2-proto-compat", checkProtoCompat},
	{"H2-gen-stale", checkGenStale},
	{"H2-rpc-registry", checkRPCRegistry},
	{"H2-idem-tx", checkIdemTx},
	{"H2-idem-secret", checkIdemSecret},
	{"H3-send-path", checkSendPath},
	{"H3-vectors", checkVectors},
	{"H4-breaker-gen", checkBreakerGen},
	{"H4-breaker-write", checkBreakerWrite},
	{"H5-claim-path", checkClaimPath},
	{"H5-dispatch-log", checkDispatchLog},
	{"C1-clock", checkClock},
	{"C3-sealed", checkSealed},
	{"C4-migrations", checkMigrations},
	{"C9-ops", checkOps},
}

// Rules lists each rule with the house mechanism it enforces.
func Rules() []string {
	adr := map[string]string{"H1": "ADR 0001 outbox and versioned config", "H2": "ADR 0005 API contract",
		"H3": "ADR 0003 signing and replays", "H4": "ADR 0004 circuit breaker", "H5": "ADR 0002 dispatching",
		"C1": "ADR 0007 time", "C3": "ADR 0008 sealed values", "C4": "db/README.md migrations",
		"C9": "ADR 0009 ops ledger and releases"}
	var out []string
	for _, r := range rules {
		out = append(out, fmt.Sprintf("%-18s %s", r.id, adr[r.id[:2]]))
	}
	return out
}

// Run checks the tree at root and prints the findings; it returns the exit status.
func Run(root string, out, errw io.Writer) int {
	repo, err := Load(root)
	if err != nil {
		fmt.Fprintf(errw, "verify: %v\n", err)
		return 2
	}
	repo.ruleIDs = map[string]bool{}
	for _, r := range rules {
		repo.ruleIDs[r.id] = true
	}
	var findings []Finding
	for _, r := range rules {
		for _, f := range r.check(repo) {
			f.Rule = r.id
			findings = append(findings, f)
		}
	}
	for _, f := range findings {
		fmt.Fprintf(out, "FAIL %s  %s: %s\n", f.Rule, f.Where, f.What)
	}
	fmt.Fprintf(errw, "verify: %d rule(s), %d finding(s)\n", len(rules), len(findings))
	if len(findings) > 0 {
		return 1
	}
	return 0
}
