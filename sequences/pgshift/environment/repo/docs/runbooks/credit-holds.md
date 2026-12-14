# Runbook: credit holds and limits

Credit control's holds (shift 0029-credit-holds, ADR 0008): a customer on hold can place orders, but they are
not invoiced until the hold is lifted. Holds are recorded in `credit_holds` with a reason, who placed them and
who lifted them.

## Put a customer on hold

`POST /staff/customers/:id/holds` `{"hold": {"reason", "note", "review_on"}}`, or `bin/rails 'credit:hold[ACCOUNT-CODE,reason,note]'`.
Reasons: `overdue`, `over_limit`, `dispute`, `manual`; `erp` is set by the ERP import only, and `legacy`
marks holds that predate the table. A customer has at most one open hold.

## Lift a hold

`POST /staff/holds/:id/release` `{"note"}`, or `bin/rails 'credit:release[ACCOUNT-CODE,note]'`. Orders
submitted during the hold are invoiced by the next worker run.

A hold with reason `erp` is lifted by the ERP when it takes the account off stop; lifting it by hand is
undone by the next import unless finance changes the ERP too.

## The nightly review

`CreditHoldsJob` runs the hold review every night after the balance refresh (`Credit::HoldReview`): it lifts
`over_limit` holds whose customer is back under its limit and lists the rest. `GET /staff/holds/review` or
`bin/rails 'credit:holds_review[YYYY-MM-DD]'` shows the list.

## Credit limits

- `GET /staff/customers/:id/credit_limit` and `.../credit_limit/history`.
- The quarterly review: `bin/rails 'credit:limit_review[YYYY-MM-DD]'` writes suggested limits
  (`PATH_OUT=` for a CSV); credit control picks the ones to apply and posts them to
  `POST /staff/credit_limits/apply` (`StaffConsole::LimitChanges`). Each change is audited.

## Aged debt

`GET /staff/aged_debt` or `bin/rails 'credit:aged_debt[path,region]'` (credit control's view, from the nightly
balances). The staff report `GET /reports/aged_debt` computes the same buckets from the invoices and payments
of the moment (ADR 0012); the two differ by the day's payments.
