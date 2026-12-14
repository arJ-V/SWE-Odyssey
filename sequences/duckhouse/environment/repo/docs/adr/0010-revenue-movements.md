# ADR 0010: Revenue movements

Status: accepted (2026-07)

## Context

Finance reports growth as movements: how MRR got from one month's close to the next (new customers,
expansion, contraction, churn, customers coming back), with net and gross revenue retention, logo counts
and cohorts for the board. Until July 2026 each of these lived in a spreadsheet built from a different
export, and the board's churn never agreed with finance's bridge. Two numbers disagreed in three ways:

- one sheet counted an account's foreign-currency MRR rising with the euro as expansion;
- one counted an account that left the CRM and one that merely stopped paying the same way;
- one rebuilt last quarter's bridge from today's accounts, the other from the accounts as they were.

MRR itself was not yet in the metric layer (docs/metrics/definitions.md). Finance wanted the movements
first, from the invoices, and the movements to follow the metric once it exists.

## Decision

**One basis.** Every movement model reads MRR from `mart_movements__mrr_basis` (month, account, plan,
`mrr_usd`) and from nowhere else. Until the metric `mrr` is registered, the basis is the subscription lines
billed in the month (`int_movements__billed_subscriptions`); once it is registered, the basis reads the
metric's model (ADR 0004), and nothing else in the movements changes. Like the metric, the basis leaves out
our own accounts.

**Measured at the month's end.** A month's MRR is what was in effect at its last instant; for the month in
progress, at the end of the business date (conventions C4). Everything a movement model reads about an
account at a month (its status, segment, owner and billing reference) is read from the account history
(`dim_accounts__history`, ADR 0006) at that same instant (`mart_movements__account_status_months`).

**Closed months.** The movements of a month finance has closed are computed from the MRR the basis gives
for it. When the metric serves closed months as finance signed them, the movements show what was signed;
the movements never recompute a closed month on their own, and book nothing into open months (MRR is a
level, ADR 0005). Movements by plan are in our plan codes (`seeds/plan_catalog.csv`), whatever codes a
signature uses.

**Today's accounts for MRR, the CRM as it was for logos.** MRR and its movements are reported under the
accounts the basis names, which are today's accounts: a month's MRR is never moved back to the account
that held it then, so last quarter's bridge does not change because an account's history did. Logos are
the CRM's accounts as they were at each month's end: a logo is an account that was active in the CRM and
whose billing reference then was billed for a subscription in the month (`mart_movements__logo_months`).

**Movement types.** For each account and month, from the month before's closing MRR (opening) to this
month's (closing):

| Type | When |
|---|---|
| `opening_balance` | the first reporting month: the books open with every account's MRR |
| `new` | no MRR last month and none ever before |
| `reactivation` | no MRR last month, some in an earlier month |
| `churn` | MRR last month, none this month |
| `fx` | an account billed in one foreign currency: its opening MRR revalued from last month's rate to this month's (`seeds/fx_monthly.csv`); a residual of up to two cents is part of it |
| `expansion`, `contraction` | any other rise or fall |
| `unattributed` | MRR no account owns (`UNMAPPED`), whatever moved |

An account's movements in a month add up to closing minus opening, to the cent, and the month's bridge
(`mart_movements__mrr_bridge`) goes from opening to closing MRR with nothing left over. The currency
effect is never growth: net new MRR and the quick ratio leave out `fx` and `unattributed`.

**Plans.** The plan view (`mart_movements__mrr_movements_by_plan`) moves every plan of a new, reactivated or
churned account with the account's type; otherwise a plan the account took up is `plan_change_in` and one it
gave up `plan_change_out`. The plans' changes add up to the account's.

**Churn and merges.** An account whose MRR stops is churn, and so is a logo the CRM closed. A merge is not
churn: the survivor carries the revenue, and the merged account's MRR and logo leave it as a transfer to
the survivor, never as a loss. Why an account or a logo left is read from the account history's status at
the month's end (`churn_reason`, `lost_reason`).

**Retention.** For a month and a window of 1, 3 or 12 months, the cohort is every account (not `UNMAPPED`)
with MRR at the window's start. Net revenue retention is the cohort's MRR in the month over its MRR then;
gross revenue retention caps each account at its start, so one account's expansion never hides another's
churn. Accounts that joined since are not in the cohort. Retention by segment puts each account in the
segment it had at the window's start.

**Cohorts.** A logo cohort is the accounts that first became logos in a month; accounts already logos in
the first reporting month form its cohort. Revenue cohorts carry the cohort's MRR from the basis.

## Consequences

- Changing how MRR is computed changes the movements through one model. A model that reads MRR another
  way is a second definition of MRR (ADR 0004) and does not ship.
- The bridges are tested to balance (`tests/movements/`), and each rule above has a unit test
  (`models/marts/movements/_movements__unit_tests.yml`); `bin/dh build --select path:models/marts/movements`
  runs them before the models they test.
- Anything that adds a status to the account history, or changes which account a customer's billing
  belongs to, reaches the movements: the churn reasons, the logos and the bridges all read them.
- The dashboards that read movements are exposures in `models/marts/movements/_movements__exposures.yml`;
  what every column means is in `docs/dictionary/movements.md`.
