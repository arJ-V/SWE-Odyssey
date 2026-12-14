package gate

import (
	"fmt"
	"strings"
)

// H1: the console's configuration (ADR 0011) is written only by internal/console, which records
// every change in the outbox: plans and tenants' quotas. No other Go code writes them, and no `sql`
// ops step does (a release that must change them on every system uses a `go` step that calls the
// console).
var consoleTables = map[string]bool{"plans": true, "tenant_quotas": true}

func checkConsoleWrite(r *Repo) []Finding {
	var out []Finding
	for _, u := range r.sql {
		if strings.HasPrefix(u.file.Path, "internal/console/") {
			continue
		}
		for _, w := range sqlWrites(u.text) {
			if consoleTables[w.Table] {
				out = append(out, Finding{Where: r.at(u.file, u.pos),
					What: fmt.Sprintf("write to %s outside internal/console", w.Table)})
			}
		}
	}
	steps, _ := loadOpsSteps(r.Root)
	for _, s := range steps {
		if s.Kind != "sql" {
			continue
		}
		for _, w := range sqlWrites(normalizeSQL(s.SQL)) {
			if consoleTables[w.Table] {
				out = append(out, Finding{Where: s.Rel, What: fmt.Sprintf("write to %s outside internal/console", w.Table)})
				break
			}
		}
	}
	return out
}
