# Postmortems

One page per incident, written within a week of it, blameless. Each says what happened, why it took
as long as it did, what changed because of it, and what is still open. The changes they record are
the reasons behind several rules in the ADRs and runbooks.

| Date | Incident | What it changed |
|---|---|---|
| [2025-06-10](2025-06-10-offline-store-locked.md) | The offline job could not open the store: a notebook held it | Read-only notebooks, `featctl query`, the offline job pages |
| [2025-08-26](2025-08-26-online-store-flushed.md) | The online store emptied for seven minutes | The store's Redis user: `fl:` keys only, no administrative commands |
| [2025-09-22](2025-09-22-days-since-last-order.md) | "We miss you" emails to customers who had just ordered | `customer_days_since_last_order@2`; the catalog says what a day is |
| [2025-10-14](2025-10-14-support-topic-field.md) | Support tickets read as missing for nine days | Landing contracts (ADR 0014) |
| [2025-12-03](2025-12-03-sessions-in-seconds.md) | A day of sessions dated 1970 | `epoch_ms` ranges in contracts; Growth's weekly input review |
| [2025-12-09](2025-12-09-stream-consumer-stopped.md) | The zone board froze for forty minutes | Monitoring of the consumer (ADR 0009) |

Writing one: copy the shape of the latest, name the file `<date>-<what>.md` after the day it started,
and add it to this table. Severity: 1 a wrong value served to a decision that cannot be undone,
2 a served feature wrong or missing, 3 a feature wrong without customer impact or a job late, 4 noise.
