# ADR 0026: Data-quality rules have an owner, a table and a severity

Status: accepted (2026-01), amended 2026-10 (owners and tables)

## Context

The first seven data-quality rules (`modules/dq/src/main/resources/dq/`) were written by the data
platform team. They checked what the bridge could get wrong: references between tables, hash
formats, operations in history. `cdcctl dq run` printed one line per rule, and the nightly job
(`dq-nightly` in `deploy/schedules.yaml`) failed when any rule had violations.

Then the reading teams started writing rules about their own data: settlement times after
capture times, credit notes within their invoice, ticket priorities from the helpdesk's list.
Those rules fail for reasons the data platform team cannot fix. The shop recorded something
unusual, or a business process produced a case finance has to review. A failing nightly job woke
the data platform on-call engineer for a refund finance had already approved.

The output also did not say who to tell, or where to start. "37 violation(s)" with no key meant
someone wrote the rule's query again by hand to find the rows.

## Decision

1. **Every rule names its owner and its table.** `owner:` is the team that answers for a failure
   (one of the catalog's teams). `table:` is the relation the rule checks, or `hist` for a rule
   over every history table. `RuleCatalog` (`RuleReport.kt`) reads both. Rules written before
   these fields existed report as `unassigned` until someone claims them.
2. **Severity says whose problem a violation is.** `error` is a fault in the data path: the
   bridge, the policy, a mart. It fails `dq run` and pages data platform. `warn` is a business case
   another team reviews, such as an over-refund going to finance's review queue. It is reported
   and never fails the run. A rule is `warn` only when its owner can say what they do with each
   violation.
3. **A rule returns the violating rows, keyed.** A rule's `sql` returns one row per violation with
   the key a reader looks up (an invoice id, a ticket id). `dq sample RULE` prints the first ones,
   so investigation starts from a row, not a count.
4. **The report is grouped by owner.** `dq run --by-owner` prints each team's failures first
   (errors, then warnings), then a count of the rules that passed. That is the morning mail each
   team gets. `--tsv` is the same report for scripts.
5. **Rules are independent.** No rule reads another rule's result, and order in `dq/index.txt`
   does not matter. Releases append at the end of the file, so new rules from the reading teams go
   above its last three lines and never conflict with a release's append.
6. **Rules state what must hold.** A rule is named for the property
   (`payments_settled_after_capture`), not the symptom. Its `description` says the property in one
   sentence and, for a `warn` rule, what the owner does with a violation.
7. **Tested on an empty and a consistent warehouse.** `DqRulesTest` runs every rule on the empty
   schema and on a consistent ledger, where each must pass. It then breaks each owned rule once,
   where it must fail. A rule that cannot be broken by any row checks nothing.

## Consequences

- `cdcctl marts consumers` lists the dq rules on a relation (`RuleCatalog.on`) beside the marts
  and exports (ADR 0024, 0025). A change to a table tells the owners of its rules.
- When a rule fails because the business changed (a new channel, a new currency), the owner
  changes the rule. When it fails because the data path is wrong, data platform fixes the path,
  never the rule.
- Two marts that must agree are checked by a rule (`ar_aging_matches_detail`). Changing one of
  them changes the other in the same release.
- A rule's query runs nightly on the whole warehouse. It is reviewed for cost like a mart: `cdcctl
  wh explain` before it merges (runbook `add-a-mart.md`).
