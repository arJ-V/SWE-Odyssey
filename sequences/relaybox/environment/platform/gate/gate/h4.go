package gate

import (
	"fmt"
	"strings"
)

// H4: internal/breaker/table_gen.go is what `relayctl gen` makes from machine.yaml.
func checkBreakerGen(r *Repo) []Finding {
	stale, err := genSumDiff(r, "internal/breaker/")
	if err != nil {
		return []Finding{{Where: "api/gen.sum", What: err.Error()}}
	}
	if stale {
		return []Finding{{Where: "internal/breaker/table_gen.go", What: "does not match internal/breaker/machine.yaml"}}
	}
	return nil
}

// H4: only internal/breaker writes endpoint_breakers (ADR 0004), and only the console
// (internal/console) writes breaker_policies (ADR 0015): no other Go code, and no `sql` ops step (a
// repair of either is a `go` step that calls the package that owns it).
var breakerTables = map[string]string{"endpoint_breakers": "internal/breaker/", "breaker_policies": "internal/console/"}

func checkBreakerWrite(r *Repo) []Finding {
	var out []Finding
	for _, u := range r.sql {
		for _, w := range sqlWrites(u.text) {
			owner, ok := breakerTables[w.Table]
			if ok && !strings.HasPrefix(u.file.Path, owner) {
				out = append(out, Finding{Where: r.at(u.file, u.pos),
					What: fmt.Sprintf("write to %s outside %s", w.Table, strings.TrimSuffix(owner, "/"))})
			}
		}
	}
	steps, _ := loadOpsSteps(r.Root)
	for _, s := range steps {
		if s.Kind != "sql" {
			continue
		}
		for _, w := range sqlWrites(normalizeSQL(s.SQL)) {
			if owner, ok := breakerTables[w.Table]; ok {
				out = append(out, Finding{Where: s.Rel,
					What: fmt.Sprintf("write to %s outside %s", w.Table, strings.TrimSuffix(owner, "/"))})
				break
			}
		}
	}
	return out
}
