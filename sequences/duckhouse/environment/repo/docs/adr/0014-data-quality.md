# ADR 0014: Data quality: tests, freshness, the audit schema and finding consumers

Status: accepted (2026-11)

## Context

The house tests (grain, periods, the close: ADRs 0003, 0005, 0006) catch a model that breaks its own
declarations. They do not catch a model that keeps its grain and computes the wrong thing, and three
habits let such changes through:

- **Rules lived in prose.** "Tax is not revenue", "a closed month is what finance signed", "a re-delivered
  event is stored once" were in ADRs and headers. A change that broke one passed every test, because no
  test held a row small enough to show the rule.
- **Nobody read the stored failures.** dbt stores every failing test's rows in `audit`, and `bin/dh build`
  prints only the house tests'. A failing `not_null` was a line in a long log.
- **Consumers were found by memory.** Every subsystem (movements, receivables, product, customer health,
  sales, support, the exports) reads the core models. A change to `status` in the account history, the key
  of the product fact or the lines of an invoice reached readers its author never opened.

Feeds also arrive late, and before this ADR the first sign was a dashboard that stopped moving.

## Decision

### Unit tests pin the rules

- Every shared model whose rule can be shown on a few rows has dbt unit tests (`unit_tests:` in YAML).
  Subsystem marts keep theirs beside their models (`models/marts/<area>/_<area>__unit_tests.yml`); the
  core, finance and shared intermediate models keep theirs in `models/quality/` (YAML only: no model lives
  there, so ADR 0001's layers are untouched).
- A unit test states one rule in its `description` and shows it with made-up rows: accounts, customers,
  ids and dates no vendor would send (the fixtures in `models/quality/` are dated 2025, before any drop). A
  fixture never copies a vendor's or finance's values.
- A unit test lists every `ref` of its model as an input, as dbt requires: a change that adds an input to
  a model adds it to the model's unit tests.
- **A change keeps the tests.** A change to a model's rule changes the unit tests that pin it, in the same
  change, with the new rule in the description. It never deletes a test or loosens one to pass; a rule that
  no longer holds is replaced by the rule that does.

### Running them

- `bin/dh build` runs every test in the order of the models. `bin/dh test` runs the tests alone, on the
  warehouse as built: `--unit`, `--data`, `--model <m> [--children]`, and `--changed`, which selects the
  models the working tree changed (git) and their direct readers. Run `bin/dh test --changed` before a
  change ships.
- `bin/dh test --tools` runs the `dh` package's own tests (`tests/dh`): scratch directories and
  warehouses, no network, no dbt. The release runner, the deploy, the backfill and the ledger are covered
  there; a change to them changes their tests with them.

### The audit schema

- Every data test stores its failing rows in `audit` (`store_failures`, `dbt_project.yml`), one relation
  per test, replaced each time the test runs. `bin/dh audit` lists the tests holding rows, with their model
  and last result; `bin/dh audit <name>` prints the rows. A relation no test writes any more is stale and
  says nothing about the tree.
- `audit` is written by dbt's tests only. Nothing else builds into it and no model reads it.

### Freshness

- A feed is fresh when its newest partition is at most 1 day older than the as-of day; it warns past 1 day
  and errors past 3. A source may declare its own policy (`meta.freshness: {warn_after_days,
  error_after_days}`).
- The as-of day is the business date (conventions C4), never the wall clock: the same drops give the
  same answer whenever they are checked.
- Finance's close is not a daily feed: a month is closed within 10 days of its end, and every closed month
  has its signed files.
- Only the feeds the sources declare are judged. `bin/dh freshness` also compares each incremental fact's
  newest partition with its landing's: a fact behind its landing waits for the next nightly run (ADR 0007).

### Consumers are listed, not remembered

- Before a change to a shared model's columns, grain or meaning, list what reads it:
  `bin/dh lineage <model>` (every level down, the exposures and the exports), `--column <c>` for the
  readers that name a column, `--paths` for the files. `bin/dh explain <model>` gives the model's grain,
  contract, tests, exemptions and the ADRs that apply.
- A change that alters what a column means changes its readers in the same change, or states in the
  change why each reader is unaffected. Exports are contracts with other teams (ADR 0013): their columns
  change only with their owner told.

## Consequences

Rules have rows. A change that breaks a pinned rule fails `bin/dh build` and `bin/dh test` with the
rule's description and a diff of the rows, and the change must say which rule it replaced. Unit tests run
with their models, so a build costs a few seconds more; `bin/dh test --unit` runs all of them in under ten.
`bin/dh lineage` is only as good as the names: a reader that renames a column ends a `--column` trail, so
read the lines it prints and fall back to `--down` when in doubt.
