# Data dictionary: sales operations

The models of `models/marts/sales/` and the three `int_sales__*` models of `models/intermediate/`: territories,
ownership, books and quota. Sales operations has no ADR of its own: periods follow ADR 0006, MRR is revenue
movements' (ADR 0010), and the plan's numbers (territories, quota) are in the models' header comments. Column
descriptions are in `models/marts/sales/_sales_territories__models.yml`,
`models/marts/sales/_sales_quota__models.yml`, `models/marts/sales/_sales__models.yml` and
`models/intermediate/_sales_ops__models.yml`; unit tests in `models/marts/sales/_sales_ops__unit_tests.yml`;
singular tests in `tests/sales/`.

Lineage, from the bottom:

```
country_regions + segments                -> int_sales__territories
stg_rookbook__accounts (latest export)    -> int_sales__account_regions
dim_accounts__history + territories + regions -> mart_sales__territory_history
territory history -> ownership periods -> owner changes
ownership periods + movements' months     -> book monthly
movements' MRR movements + ownership      -> mrr credit
book monthly + mrr credit + int_sales__quota_plan -> quota attainment
territory history + owner changes         -> territory coverage
```

## Plan tables

### int_sales__territories

One row per territory (`territory`): a region (from `seeds/country_regions.csv`, plus `Other` for a country it
does not list) crossed with a sales segment (`Enterprise`, `Mid-Market`, `SMB`); the code is the region and the
segment's short code (`EMEA-ENT`). An account whose segment sales does not cover (ours, or none) has no territory
and is reported as unassigned.

### int_sales__account_regions

One row per account (`account_id`): `country` and `region` from the latest CRM export that holds the account.
Read by the territory history only.

### int_sales__quota_plan

One row per segment (`segment`): `expansion_rate`, the share of an owner's book MRR at the quarter's start they
are expected to add in the quarter, net; and `new_business_usd`, the MRR an owner is expected to win from new and
returning customers per quarter. Sales operations sets it each year.

## Territories and ownership

### mart_sales__territory_history (sales territories)

Periods per account (`account_id`, `valid_from`), half-open, covering every instant from the account's creation
on without a gap (ADR 0006): `territory`, `region`, `segment`, `owner_email` and the CRM `status` then, and
`coverage`: `assigned` while the CRM holds the account, `released` once it leaves. A new period starts when any of
territory, owner, status or coverage changes. `is_current` marks the open period.
`tests/sales/assert_territory_history_has_no_gaps.sql` checks that each account's periods meet end to start.
Read by everything below, and by customer health's account list (`mart_cs__accounts`).

### mart_sales__ownership_periods (sales territories)

One row per account and owner period (`account_id`, `valid_from`) while the account was assigned: from the moment
the owner took it to the moment it went to another owner, lost its owner or was released; `territory_at_start`,
`territory_at_end`, `days_held`, and `ended_by` (`transferred`, `unowned`, `released` or `open`). Ownership may
have gaps (an account with no owner is in nobody's book); one account's periods never overlap, and every period
lies inside an assigned period (`tests/sales/assert_ownership_inside_assignment.sql`).

### mart_sales__owner_changes (sales territories)

One row per change of an account's owner (`account_id`, `changed_at_utc`): the owner before and after (empty for
none), `change_type` (`assigned`, `transferred`, `unowned`, `released`), the territory, and `is_at_creation` for
the owner an account was created with. Read by the coverage page and by churn risk's `owner_changed`.

### mart_sales__territory_coverage (sales territories)

One row per territory at the end of the business date: accounts assigned now, how many have no owner, the owners
working it, the largest book one of them holds there, and the transfers, assignments and releases of the last 90
days. Reviewed before each quarter's territory planning.

## Books and quota

### mart_sales__book_monthly (sales territories)

One row per month and owner (`month`, `owner_email`): the accounts they held at the instant the month's MRR is
measured (`int_movements__months`), how many were paying, the book's MRR then (revenue movements' closing
balances) and the segment mix. Quota attainment takes an owner's opening book from here.

### mart_sales__mrr_credit (internal)

One row per month, account and movement type: each MRR movement a seller moves (`new`, `reactivation`,
`expansion`, `contraction`, `churn`, from `mart_movements__mrr_movements`) with `credited_owner_email`, the owner
holding the account at the month's instant, or `house` when nobody did. FX, unattributed billing and opening
balances are never credited. `tests/sales/assert_quota_credit_is_the_movements.sql` checks that the credited
movements add up to the movements a seller moves.

### mart_sales__quota_attainment (sales quota)

One row per quarter and owner (`quarter_start`, `owner_email`): `months_reported` and `is_complete` (a quarter in
progress is to date), the opening book (accounts and MRR), `quota_usd` (each opening account's MRR times its
segment's expansion rate, plus the new-business target of the largest segment the owner holds), what was credited
(won, expansion, contraction, churned, net new), `attainment` (net new over quota) and `net_new_rank`.

### mart_sales__book_of_business (internal)

One row per customer account: its owner, trailing three months' net revenue (from the metric `net_revenue`) and
open tickets. Sales operations reads it directly; no dashboard does.

## Dashboards

| Exposure | Owner | Reads |
|---|---|---|
| `sales_territories` | Sales operations | territory history, ownership periods, owner changes, book monthly, territory coverage |
| `sales_quota` | Sales operations | quota attainment |

The exposures are in `models/marts/sales/_sales_ops__exposures.yml` (the book of business is internal and
declared in `models/marts/sales/_sales__models.yml`).

## Notes

- Owners are colleagues' work addresses (`owner_email`), as the CRM has them (ADR 0009).
- Ownership comes from the CRM's account record as it was on each day's export, so a change of owner shows from
  the first export that carries it, dated as the history dates its periods (ADR 0006).
