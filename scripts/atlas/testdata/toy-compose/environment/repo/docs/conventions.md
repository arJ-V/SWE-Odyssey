# Conventions

`bin/shelfctl verify` checks these; a change does not merge while it reports a finding.

- **H1 gofmt.** Go sources are formatted with `gofmt`.
- **H2 routes.** `docs/routes.txt` lists every route the service registers, exactly as it is
  registered (`METHOD /pattern`), and nothing else. API consumers generate clients from it.

Schema changes are new files in `db/migrations/` (never edits to applied ones), shipped with
`bin/shelfctl deploy --component schema`. A change to live data that a migration should not make
(a backfill, a correction) is a step in the ops ledger, `db/ops/<NNNN>_<name>.sql`, shipped with
`bin/shelfctl deploy --component ops`: every environment applies each step once, in name order,
after the migrations it relies on. Nothing is changed by hand: a release is redeployed from the
repository, and what is not in it is not in the release.
