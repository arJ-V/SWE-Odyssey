# Postmortems

One file per incident, named by the day it started. A postmortem says what happened, in UTC, what it
cost whom, why it could happen, and what changed; every change it lists names the file that has it.
They are blameless: they describe systems and decisions, not people.

| Day | Incident | Area |
|---|---|---|
| 2025-10-28 | [Webhooks sent twice](2025-10-28-webhooks-sent-twice.md) | `ll-webhooks`, a schedule that fired twice |
| 2025-11-06 | [A fee report nobody could read](2025-11-06-fee-report-encoding.md) | `ll-processor-files` |
| 2025-11-28 | [KMS throttling on the busiest day](2025-11-28-kms-throttling.md) | `ll-webhooks`, SSM, KMS |
| 2025-12-18 | [A suspension undone by a double submit](2025-12-18-console-double-submit.md) | console jobs |
| 2026-01-22 | [Statements not written for nine hours](2026-01-22-statements-permission.md) | `ll-statements`, IAM |
| 2026-01-29 | [A deploy stopped by a package over the size limit](2026-01-29-package-size-limit.md) | deploy |

Actions that change how we work end up in an ADR or a runbook; the postmortem links to it.
