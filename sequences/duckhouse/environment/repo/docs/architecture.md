# Architecture

```
/srv/drops/<vendor>/<feed>/dt=YYYY-MM-DD/<batch>      the vendors' files, as delivered (read-only)
/srv/finance-close/                                   finance's calendar, signed numbers, code list (read-only)
/srv/warehouse-prod/duckhouse.duckdb                  production's warehouse (read-only; deploys copy it)
        |
        v  sources (models/staging/<vendor>/_<vendor>__sources.yml), read as text
staging        stg_<vendor>__<entity>      views: one source each, typed, cleaned, with drop metadata
intermediate   int_<entity>__<what>        tables: joins, calendars, crosswalks, revenue, the close
core           dim_<entity>, fct_<entity>  tables and incremental facts
marts          mart_<area>__<name>         what dashboards read (exposures)
metrics        mtr_<metric>                the metric layer: one model per registered metric
legacy         models/legacy/              the old board rollup (being retired)
```

The layers and naming rules are ADR 0001; how vendor files are read is ADR 0002; grain and contracts
ADR 0003; the metric layer ADR 0004; the month-end close ADR 0005; histories ADR 0006; incremental
facts and retention ADR 0007; release steps ADR 0008.

## Data flow

- **Revenue.** Tallybird invoices and lines become `int_revenue__lines` (USD by the UTC month of the
  invoice); credits are added in `int_revenue__computed_monthly`. Finance's close
  (`int_revenue__close`) serves the closed months; `int_revenue__adjustments` books what changed into
  the first open month; `mart_finance__revenue_monthly` puts the three together, and `mtr_net_revenue`
  reads it.
- **Accounts.** Rookbook's daily exports become `dim_accounts` (today) and `dim_accounts__history`
  (periods). Tallybird customers reach accounts through `int_accounts__crosswalk`; Plover and Siskin
  carry account numbers (`dh_account_key`).
- **Product.** Siskin events become the incremental `fct_product_events`; `mtr_active_accounts` and
  `mart_product__weekly_active` read it.
- **Support.** Plover's events become the incremental `fct_ticket_events`; the support marts, the
  ticket metrics and the board read it.
- **Board.** `mart_exec__kpi_board` is the monthly page of the board pack.

## Running it

Production's warehouse is the only copy of history older than the landing window. A release is
`bin/dh deploy --all` on top of it (docs/runbooks/releases.md); the nightly job runs `bin/dh nightly`
and the weekend backfill `bin/dh backfill` (docs/runbooks/nightly-runs.md). `ops.runs` and
`ops.releases` record what production has run (`bin/dh status`).
The business date is the latest day Tallybird delivered invoices (conventions C4).

## Gates

`bin/ducklint check` reads the dbt manifest and the models' SQL and enforces ADRs 0001-0005 statically.
`bin/dh build` runs dbt's tests, contracts included, and prints the house tests' failures. Both must
pass before anything ships.

## Subsystems

The layers above are shared. On top of core and the metric layer, each subsystem owns a mart area, its flat
intermediate models (`models/intermediate/int_<area>__*`, ADR 0001: no folders below `intermediate/`), its YAML,
its unit tests and its dashboards.

| Subsystem | Marts | Intermediate | Rules | Reads from below | Dictionary |
|---|---|---|---|---|---|
| Finance's revenue | `models/marts/finance/` | `int_revenue__*`, `int_calendar__*` | ADR 0005 | Tallybird lines and credits, the close | docs/dictionary/core.md |
| Revenue movements | `models/marts/movements/` | `int_movements__*` | ADR 0010 | billed subscription lines, the account history at each month's end, FX | docs/dictionary/movements.md |
| Receivables and deferred revenue | `models/marts/receivables/` | `int_ar__*`, `int_deferred__*` | ADR 0011 | invoices at their latest revision, revenue lines and credits, the crosswalk, movements' months | docs/dictionary/receivables.md |
| Product analytics | `models/marts/product/` | `int_product__*` | ADR 0012 | the product fact (through `mart_product__events` only), `mtr_active_accounts` | docs/dictionary/product.md |
| Customer health | `models/marts/cs/` | `int_cs__*` | ADRs 0010-0012 | movements, receivables, product and support marts; the account history | docs/dictionary/cs.md |
| Sales operations | `models/marts/sales/` | `int_sales__*` | ADR 0006, ADR 0010 | the account history, movements | docs/dictionary/sales.md |
| Support | `models/marts/support/` | `int_support__*`, `int_plover__*` | ADR 0007 | the ticket fact | docs/dictionary/support.md |
| Exports | `models/marts/exports/`, `exports/` | none | ADR 0013 | marts and metrics only | docs/dictionary/exports.md |
| The board | `models/marts/exec/` | none | ADR 0004 | the metrics, the legacy rollup (DATA-311) | docs/dictionary/core.md |

Dashboards are exposures: the original four in `models/exposures.yml`, each subsystem's in
`models/marts/<area>/_<area>__exposures.yml` (or `_<area>_<topic>__exposures.yml`). Unit tests for a subsystem's
models sit beside them; those for core, finance and the shared intermediate models are in `models/quality/`
(ADR 0014). Singular tests are in `tests/<area>/`.

Three rules hold the subsystems together:

- **One definition per number.** A subsystem reads a number from the model that defines it: MRR from the
  movements' basis (ADR 0010), net revenue and active accounts from their metrics (ADR 0004), an invoice's
  revenue from the revenue lines (ADR 0011), product activity from `mart_product__events` (ADR 0012). A second
  calculation of the same number does not ship, however close it comes.
- **Accounts as they were, money under today's accounts.** Status, segment, owner and region at a month are read
  from the account history at that month's measured instant; MRR, receivables and deferred revenue are
  reported under the account the crosswalk names today (ADR 0010, ADR 0011).
- **Subsystems read each other's account-level marts, not their internals.** Customer health reads
  `mart_receivables__customer_balances`, `mart_product__account_engagement`, `mart_support__account_weekly` and
  revenue movements' account months; the exports read the marts they send. A change inside a subsystem that keeps
  those marts' meaning reaches no one else.

## Shared contracts

What the subsystems rely on from core and the shared intermediate models. A change to any of these is a change
to every subsystem that reads it: list them first (`bin/dh lineage <model> --column <c>`), and change them in the
same change or say why each is unaffected (ADR 0014, "Consumers are listed, not remembered").

| Contract | Model | Relied on for |
|---|---|---|
| Revenue lines: one row per line, USD at the invoice month's rate, under the crosswalk's account | `int_revenue__lines` | finance's revenue, movements' billed subscriptions, receivables' revenue part, deferred revenue |
| Credits per account and month | `int_revenue__credits` | finance's revenue, receivables' roll-forward |
| Customers to accounts | `int_accounts__crosswalk` | everything billed |
| The account history's periods and their attributes | `dim_accounts__history` | revenue movements, sales operations, customer health, the exports' accounts |
| Today's accounts | `dim_accounts` | names, regions and segments wherever an account is shown |
| The product fact's grain and account | `fct_product_events` | product analytics (through one model) and the metric |
| The ticket fact | `fct_ticket_events` | support, the support metrics |
| The reporting calendar and the business date | `int_calendar__months`, `int_calendar__business_date` | every monthly and "as of today" model |
| The metrics' rows | `models/metrics/mtr_*` | every mart that shows a metric |
| The exports' columns | `exports/*.yml` | other teams' tools (ADR 0013) |

## Tools

`bin/dh` and `bin/ducklint` are the repository's tools (README.md lists the operating commands). The data-quality
commands of ADR 0014:

```
bin/dh test [--unit|--data|--tools] [--model M] [--children] [--changed]
                                         the tests, without a build: unit tests, data tests, dh's own tests
bin/dh lineage <model> [--up|--down] [--column C] [--paths]
                                         what a model reads and everything that reads it, to dashboards and files
bin/dh explain <model|exports/NAME.yml>  one page: grain, contract, tests, exemptions, ADRs, exports
bin/dh freshness [--as-of DAY] [--source S]
                                         have the feeds arrived as of the business date; has each fact caught up
bin/dh audit [<name>]                    the failing rows the tests stored in `audit`
```

On call, the first three commands are `bin/dh status`, `bin/dh freshness` and `bin/dh audit`
(docs/runbooks/on-call.md); before a change to a shared model, `bin/dh lineage` and `bin/dh explain`; before it
ships, `bin/dh test --changed`.

## Decisions and documents

| ADR | Decision |
|---|---|
| 0001-0008 | layers, vendor drops, grain and contracts, the metric layer, the close, histories, incremental facts, release steps (above) |
| 0009 | data retention and privacy: what is kept, where, for how long, and what about people may go past staging |
| 0010 | revenue movements: one basis for MRR, movement types, retention, cohorts, churn |
| 0011 | receivables and deferred revenue: one invoice, terms and aging, the roll-forward, the allowance, collections |
| 0012 | the product model: one source of events, keyed as the fact keys it, the metric's accounts and users, sessions |
| 0013 | export contracts: specs, typed columns, keys, the CRM's accounts, all or nothing |
| 0014 | data quality: unit tests, `dh test`, the audit schema, freshness, finding consumers |

- `docs/dictionary/`: what one row of each model is, by area.
- `docs/runbooks/`: how to operate it (nightly runs, releases, the close, on call, restatements, export
  contracts, cost, vendor feeds, sandboxes, querying).
- `docs/postmortems/`: incidents we learned from.
- `docs/vendors/`: what each vendor told us when we connected it.
- `docs/metrics/definitions.md`: what each metric means, as agreed with its owner.
- `docs/glossary.md`: the words.

## Running costs

A full build from nothing and a deploy on production each have a budget, and each subsystem builds alone with
`bin/dh build --select +path:models/marts/<area>` (docs/runbooks/cost.md). Production's warehouse only grows,
by the facts' rows; everything else in it is rebuilt every night (ADR 0009).
