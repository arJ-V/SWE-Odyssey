# ADR 0020: billing reads the usage the tenant is shown; the usage report is a reading of the catalog

Status: accepted

## Context

Storage was invoiced from a spreadsheet that finance filled each month by hand: a usage figure copied
from wherever it was easiest to find that month, and the plan from the CRM. Nobody could say
afterwards which number an invoice had used. One customer disputed an invoice whose figure was a
month older than the one its portal page showed; the dispute took three weeks, because the figure
could not be traced to anything.

The usage report that wrote `used_bytes` every night ran from a cron host outside this repository,
with its own copy of the list of rendition kinds.

## Decision

**The usage report is in this repository**, as the `nightly` action of `mv-billing` (services/billing).
For every tenant it adds up what each asset record says the asset holds: the original's `size_bytes`
and, for every kind in the registry (ADR 0001) whose catalog field the record sets, its entry in
`rendition_sizes`. It writes each tenant's report (totals by state and by file kind) to the
`mv-reports` bucket and the tenant's total to `used_bytes`, with `usage_reported_at`
(common/usage_report.py, the one place that writes it for the report). It reads the catalog only,
so two nights' reports differ only where the catalog did.

**Billing reads `used_bytes`.** The daily billing file (`billing/daily/<date>.csv`) takes each
tenant's figure from its tenant record, the figure the tenant is shown, and states where that figure
came from (`usage_basis`) and when (`usage_as_of`). It never works out usage itself. The monthly file
adds a month's daily rows up per tenant (average and peak) for the invoicing system, which holds the
prices.

**Billing reads no contract.** Whatever a customer agreed (ADR 0009) is applied where it applies;
billing takes the figure as recorded and prices it by plan, in the invoicing system.

## Consequences

- `used_bytes` has one writer. If usage comes to be kept some other way, the report stops writing
  it, `BASIS` in services/billing/bill.py names the new source, and billing needs no other change.
- Usage is as current as its last writer. Between nightly runs, uploads of the day are not in it.
- The report reads every asset record of every tenant once a night with a projection that leaves out
  metadata; for libraries of our size a run takes seconds.
- Reports and billing files are kept in a versioned bucket: a day run again keeps the earlier run's
  files as older versions, so a corrected invoice can be traced to the file it replaced.

## Enforcement

Review, and the tests in `tests/billing/`: kinds from the registry, every state counted and shown,
billing rows from the tenant record only, the role covering exactly what the function calls.
