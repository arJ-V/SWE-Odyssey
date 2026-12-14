# Metering

`gk-meter` counts billable usage from the access records (ADR 0012). Finance runs
`gk-meter export yesterday --dir <their drop>` once a day; everyone else reads with `gk-meter day`.
These are the rules for running it and for changes that reach it.

## Running it

- The meter reads the gateway's database with the same `PG*` settings and writes nothing there.
  Point it at a rehearsal copy (`PGDATABASE=gatekeep_rehearse`) to see what a change does to a day
  before it ships.
- Export a day once it is over. The exporter refuses today, days that start before the access
  history (records are kept 14 days), and any day with usage on a tier the rate card does not name.
  A refused export is never replaced by a file edited by hand: fix the card or the date.
- A re-export of a day replaces the file only with `--replace`, and only after finance has
  withdrawn the earlier one. The file carries the units each line was priced at, so an invoice can
  always be explained from its own file.
- `gk-meter day <day> --tenant <t> --excluded` answers "why is my invoice lower than my count":
  every record the tenant's credentials made is either billed or listed under a reason.

## Changes that reach it

- A refusal carries its error code on its access record (ADR 0006, ADR 0010). A refusal recorded
  without its code, or with the status of a served request, is billed to the tenant.
- A route's tier is its price. Moving a route between tiers, or adding a tier, changes invoices:
  agree it with finance, and add the tier to `crates/gk-meter/rates.toml` in the same change.
- `actor_tenant` is who pays: the tenant of the credential that made the call, whichever tenant's
  data it read.
- `cargo test -p gk-meter` pins the rule; `cargo test -p gk-meter -- --ignored` also recounts a
  day of the workstation's history in SQL and compares.
