# Postmortems

Written after an incident that lost data, sent a wrong number to someone who used it, or kept a reader
without their numbers for a business day. They are blameless: they name systems, files and decisions, never
people. They are kept as written; what changed since is in the ADRs and runbooks they led to.

| When | Incident | Led to |
|---|---|---|
| 2025-09 | [Plover sent ticket event times in milliseconds](2025-09-plover-epoch-change.md) | ADR 0002 practice: declarations are checked against the files, and nothing is patched before the vendor answers |
| 2026-02 | [A month's euro rate typed wrong in the FX seed](2026-02-fx-seed-typo.md) | the close's invariant used as designed; seed changes reviewed as data |
| 2026-03 | [The toolchain upgraded under a running nightly](2026-03-dbt-upgrade.md) | one toolchain, replaced whole; upgrades rehearsed on a copy |
| 2026-04 | [The nightly run failed on a full disk](2026-04-disk-full-nightly.md) | `ops.runs`; docs/runbooks/cost.md's disk rules |
| 2026-05 | [The CRM refused our billing file for four days](2026-05-crm-export-outage.md) | ADR 0013 (export contracts) |

## Writing one

File it as `YYYY-MM-<what>.md`, by the month the incident started, within a week of it closing. The sections,
in order:

- **Summary**: two or three sentences a reader outside the team understands.
- **Impact**: who saw what wrong, for how long, and whether any of it reached a decision or a file.
- **Timeline**, in UTC: what was seen, what was done, by which system; no names.
- **What happened**: the mechanism, from cause to what the reader saw.
- **Why it was not caught**: which check could have caught it and did not, or why none existed.
- **What went well**: what limited the damage. This is usually a rule that held.
- **Actions**: each with its state (done, with the file or change that did it, or open, with who has it).
- **Lessons**: what a person working here should do differently, as a rule.

Name the files and models involved. Do not paste customers' data, account names or amounts that identify a
customer: counts and totals are enough. An incident that changed a closed month, a stored fact or a file a
reader imported also follows docs/runbooks/restatements.md.
