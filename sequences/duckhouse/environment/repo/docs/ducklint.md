# ducklint

The house rules as a gate. `bin/ducklint check` parses the project with `dbt parse` (nothing runs
against a warehouse), renders each model's SQL, parses it with DuckDB's own parser and checks it
against ADRs 0001 to 0005 and 0008. The rules ship as the `ducklint` package of the warehouse's
toolchain (`/opt/dh-venv`), like any linter; `ducklint.toml` in this repository parameterizes them and
holds the exemptions.

```
bin/ducklint check                  everything
bin/ducklint check --rule H2        one family (or one rule: --rule H3-contract)
bin/ducklint check --model stg_tallybird__invoices
bin/ducklint rules                  the rules
```

## Output

One line per finding, sorted by rule, path and line; a summary on stderr; exit 1 on any `FAIL`.

```
FAIL <rule> <path>[:<line>] <object>: <what is wrong>
WAIVED <rule> <path>[:<line>] <object>: <what is wrong> (<ticket>, until <date>)
```

A message says what is wrong and where. It does not say what to write: the ADR behind the rule does.

## Families

| Family | ADR |
|---|---|
| H1 Layers and naming; hooks (`H1-hook`) | 0001; 0008 |
| H2 Vendor drops | 0002 |
| H3 Grain and contracts | 0003 |
| H4 Metric layer and consumers | 0004 |
| H5 Month-end close | 0005 |

## Exemptions

`ducklint.toml` lists exemptions: a rule and the model or source it waives (for a finding about one
column, `<model>.<column>`), with an owner, a ticket and an expiry. A waived finding prints as `WAIVED` and never fails. The expiry is printed, never
compared with a clock; owners are expected to retire their exemptions. An exemption that no longer
matches a finding fails (`H1-exemption`); `--floor` skips that rule (used when an older ducklint checks
a newer tree).

## Not checked here

ducklint checks SQL against what the project declares, not against the data: a column declared with
the wrong clock passes. Which clock and which sentinels a vendor really uses is in its drops.
`bin/dh build` runs the tests that look at data (grain, periods, the close).
