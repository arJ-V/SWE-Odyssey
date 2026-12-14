# Runbook: a data-quality rule fails

The nightly `dq-nightly` job (`deploy/schedules.yaml`, 03:00 UTC) runs every rule in
`modules/dq/src/main/resources/dq/index.txt`. An `error` rule with violations fails the job and
pages data platform. A `warn` rule is reported to its owner's morning mail and fails nothing (ADR
0026). This runbook sets the rules for handling a failure. The rule's YAML says what it checks,
and its `owner:` says who answers for it.

## First: whose failure is it

| The rule | Its owner | Usually means | Who acts |
|---|---|---|---|
| a reference or format rule on bridge-written data (hash formats, references between tables, history operations) | data-platform | a data-path fault: decoding, the policy, the applier, a backfill | data platform, now |
| a business rule (`warn`), such as an over-refund | the reading team | a business case for that team's review | the owner, in working hours |
| a business rule (`error`) owned by a reading team | the reading team | data the shop recorded that breaks the team's own rule | the owner, with us if the cause is in the data path |
| a rule comparing two marts (`ar_aging_matches_detail`) | the marts' owner | the two marts no longer follow the same rule | whoever changed one of them last |

`cdcctl dq run --by-owner` groups the night's results this way. Errors come first, then warnings,
then the count of passing rules per team.

## Rules while investigating

- **Start from a row.** `cdcctl dq sample RULE` prints the first violating rows with their keys.
  Then use `cdcctl wh history <table> <key>` to see how each one got there, and compare with the
  source (`psql` as the builder role, read-only). A count says how much. A row says why.
- **Ask when it started.** Read the violating keys' history (`cdcctl wh history`) for the first
  change that broke the rule, and compare its time with the release log. A rule that starts
  failing on a release day points at the release, and one that starts on a quiet day points at the
  shop.
- **The source is the reference for bridge-written data.** If the warehouse disagrees with the
  shop, that is a parity question (`cdcctl verify-parity --table T`, runbook `parity-drift.md`),
  and the rule only noticed it first. If the warehouse agrees with the shop, the data is what the
  shop recorded, and the question goes to the rule's owner.
- **Do not change the rule to make it pass.** Demoting an `error` rule to `warn`, adding an
  exception for the night's keys, or loosening a condition: each needs the owner's agreement in a
  reviewed change, with the reason in the rule's `description`. Never do it on call.
- **Do not change the data to make it pass.** A row is never edited to satisfy a rule. If the
  warehouse is wrong, the fix is in the data path (the code, the policy, a backfill as an ops
  step: runbook `backfills.md`). If the shop is wrong, the shop fixes it, and the stream brings the
  fix.

## What closes a failure

- **A data-path fault:** the fix shipped in a release, any backfill applied, parity clean for the
  table, and the rule passing on the next night's run. The incident note names the release.
- **A business case:** the owner has the violating keys and has said what they will do. For a rule
  that will keep firing on such cases, the owner decides whether it should be `warn` (ADR 0026,
  rule 2), and changes it in a reviewed change.
- **A rule that was wrong:** the rule's fix in a release, with a line in `DqRulesTest` that the
  fixed rule passes on the case it failed on and still fails on the case it is meant to catch.

## Writing a new rule after an incident

An incident that a rule would have caught earlier gets a rule, if the property can be stated
precisely and checked cheaply. Follow `add-a-mart.md`, "Data-quality rules":

- name the property, not the symptom;
- give it an owner and a table;
- return keyed rows;
- make it `error` only if a violation is a fault in the data path;
- break it once in `DqRulesTest`;
- insert it above the last three lines of `index.txt`.

Check its cost with `cdcctl wh explain` on a restored warehouse before it merges. A rule that
scans every history table runs every night, on the whole warehouse.
