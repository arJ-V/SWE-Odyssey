package streamctl

// `streamctl schemas history [SUBJECT...]`: our own contracts' history, checked offline from
// schemas/ (ADR 0025): every version of each owned subject against the one before at FULL, and an
// enum symbol added only after a version gave the enum a default (ADR 0001 rule 5). It is what the
// registry would say at deploy, before deploy; it reads no registry and checks no other team's
// subject.

import (
	"context"
	"fmt"

	"streamyard/pkg/registry"
)

func init() {
	extend("schemas", "history", "history [SUBJECT...]: our subjects' versions checked at FULL, offline", runSchemasHistory)
}

func runSchemasHistory(ctx context.Context, c *cli, args []string) error {
	only, err := parse(c.flags("schemas history"), args)
	if err != nil {
		return err
	}
	subjects, findings, err := registry.CheckHistory(c.repo())
	if err != nil {
		return err
	}
	if len(only) > 0 {
		keep := map[string]bool{}
		for _, s := range only {
			if _, ok := subjects[s]; !ok {
				return fmt.Errorf("schemas history: %s is not a subject of schemas/", s)
			}
			keep[s] = true
		}
		for s := range subjects {
			if !keep[s] {
				delete(subjects, s)
			}
		}
		var kept []registry.HistoryFinding
		for _, f := range findings {
			if keep[f.Subject] {
				kept = append(kept, f)
			}
		}
		findings = kept
	}
	if err := registry.WriteHistoryReport(c.out, subjects, findings); err != nil {
		return err
	}
	if len(findings) > 0 {
		return errQuiet
	}
	return nil
}
