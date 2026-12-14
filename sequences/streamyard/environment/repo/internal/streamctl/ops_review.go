package streamctl

// `streamctl ops lint` and `streamctl ops plan`: the ledger review of ADR 0024 as commands. lint
// checks every step of deploy/ops against this tree's topics.yaml, services.yaml, dlq.yaml,
// schemas/ and the operations internal/ops registers (pkg/ledger Lint); plan says what the next
// `streamctl deploy` would run against this environment's database, in order: pending pre-phase
// steps, pending migrations, pending post-phase steps (pkg/ledger NewPlan). Both only read.

import (
	"context"
	"fmt"

	"github.com/jackc/pgx/v5"

	"streamyard/internal/deploy"
	"streamyard/internal/ops"
	"streamyard/pkg/ledger"
	"streamyard/pkg/pg"
)

func init() {
	extend("ops", "lint", "lint: check deploy/ops against the repository", runOpsLint)
	extend("ops", "plan", "plan: what the next deploy runs, in order", runOpsPlan)
}

// lintContext is the repository's lint context with the registered operations.
func lintContext(root string) (*ledger.Context, error) {
	lc, err := ledger.LoadContext(root)
	if err != nil {
		return nil, err
	}
	known := map[string]bool{}
	for _, o := range ops.List() {
		known[o[0]] = true
	}
	lc.Ops = func(name string) bool { return known[name] }
	return lc, nil
}

func runOpsLint(ctx context.Context, c *cli, args []string) error {
	if _, err := parse(c.flags("ops lint"), args); err != nil {
		return err
	}
	root := c.repo()
	steps, err := ledger.Load(root)
	if err != nil {
		return err
	}
	lc, err := lintContext(root)
	if err != nil {
		return err
	}
	findings := ledger.Lint(steps, lc)
	for _, f := range findings {
		c.printf("%s\n", f)
	}
	errs := ledger.Errors(findings)
	c.printf("ops lint: %d step(s), %d error(s), %d warning(s)\n", len(steps), len(errs), len(findings)-len(errs))
	if len(errs) > 0 {
		return errQuiet
	}
	return nil
}

func runOpsPlan(ctx context.Context, c *cli, args []string) error {
	if _, err := parse(c.flags("ops plan"), args); err != nil {
		return err
	}
	root := c.repo()
	steps, err := ledger.Load(root)
	if err != nil {
		return err
	}
	ms, err := deploy.LoadMigrations(root)
	if err != nil {
		return err
	}
	pool, err := pg.Open(ctx, 1)
	if err != nil {
		return err
	}
	defer pool.Close()
	var applied []ledger.Applied
	done := map[string]bool{}
	err = pg.Tx(ctx, pool, pg.Snapshot, func(tx pgx.Tx) error {
		var hasLedger, hasMigrations bool
		if err := tx.QueryRow(ctx, `SELECT to_regclass('ops_applied') IS NOT NULL, to_regclass('schema_migrations') IS NOT NULL`).
			Scan(&hasLedger, &hasMigrations); err != nil {
			return err
		}
		if hasLedger {
			rows, err := tx.Query(ctx, `SELECT number, name, kind, phase, description, checksum, applied_at, applied_by
FROM ops_applied ORDER BY number`)
			if err != nil {
				return err
			}
			applied, err = pgx.CollectRows(rows, func(r pgx.CollectableRow) (ledger.Applied, error) {
				var a ledger.Applied
				err := r.Scan(&a.Number, &a.Name, &a.Kind, &a.Phase, &a.Description, &a.Checksum, &a.AppliedAt, &a.AppliedBy)
				return a, err
			})
			if err != nil {
				return err
			}
		}
		if hasMigrations {
			rows, err := tx.Query(ctx, `SELECT version FROM schema_migrations`)
			if err != nil {
				return err
			}
			versions, err := pgx.CollectRows(rows, pgx.RowTo[string])
			if err != nil {
				return err
			}
			for _, v := range versions {
				done[v] = true
			}
		}
		return nil
	})
	if err != nil {
		return fmt.Errorf("ops plan: %s", pg.Describe(err))
	}
	var pending []string
	for _, m := range ms {
		if !done[m.Name] {
			pending = append(pending, m.Name)
		}
	}
	plan, err := ledger.NewPlan(steps, applied, pending)
	if err != nil {
		return err
	}
	return plan.WriteText(c.out)
}
