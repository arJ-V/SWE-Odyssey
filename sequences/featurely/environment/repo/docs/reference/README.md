# Reference

Look-up pages for people writing code against the store. The decisions behind them are in
[../adr/](../adr/); procedures are in [../runbooks/](../runbooks/). When a page here and an ADR
disagree, the ADR is the contract and this page is out of date: fix the page.

| Page | What |
|---|---|
| [sdk.md](sdk.md) | The Python API a consumer or a job uses: `FeatureClient`, configuration, the clock, the registry, missing values, errors, accounts, scoring, saved datasets |
| [entry-points.md](entry-points.md) | The functions featctl calls in the store, what each gets and returns, and the plugin and consumer contracts |
| [commands.md](commands.md) | Every `bin/featctl` command and plugin, its flags and exit codes, and the production jobs that run them |
| [configuration.md](configuration.md) | Environment variables, `featurely.yaml`, what lives under `$FEATURELY_HOME`, and the repository's configuration files |

Field-level descriptions of what lands, what the offline store holds and what the jobs write are in
the [data dictionary](../data-dictionary/README.md).

Conventions used throughout:

- A **ref** is `<name>@<k>`, one version of one feature (ADR 0001). Code names refs as literals.
- An **instant** is UTC: epoch milliseconds in events, a naive `TIMESTAMP` holding UTC in DuckDB, ISO
  8601 with `Z` on the command line and in configuration (ADR 0002).
- **Money** is an integer number of minor units (cents). Averages of money are float64 minor units.
  Dollars appear only at the edge, in a transform or a report column whose name says `_usd`.
- **"The house clock"** is `featurely.clock.now()`. In a sandbox it is pinned by `FEATURELY_NOW`.
