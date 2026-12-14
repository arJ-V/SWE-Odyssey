# Postmortem 2025-12-03: a day of sessions dated 1970

Status: closed. Severity: 2 (a served feature wrong for a day). Author: feature-store on-call.

## What happened

The mobile team's session collector, rewritten in a new language, shipped on 2025-12-02 with
`time_ms` in seconds. Batches landed normally. The nightly run of `customer_sessions_30d@1` at
2025-12-03 counted none of that day's sessions (they fell 56 years before the window), and Growth's
churn scores for frequent app users rose for one day. The parity check passed: serving and training
agreed on the wrong value.

## Timeline (UTC)

- 2025-12-02 16:10 collector release; batches carry seconds.
- 2025-12-03 00:10 offline job; sessions counts drop by a fifth.
- 2025-12-03 09:30 Growth asks why churn risk jumped for active users.
- 2025-12-03 11:05 cause found with `featctl landing show`; the mobile team rolls back.
- 2025-12-03 14:00 the fixed collector is live. The day's sessions stay in the landing area as they
  landed (batches are immutable, ADR 0005), so the counts for 2 December stay short until they
  leave the 30-day window; Growth was told which customers' scores to discount until then.

## What we changed

- Landing contracts (ADR 0014) declare `time_ms` as `epoch_ms`, which must fall between 2015 and 2035:
  the report flags seconds the next morning.
- Growth's weekly model review now compares each input's mean with the week before and asks the
  feature store about any that moved by more than a third.

## Follow-ups not done

- A volume monitor (events per source per day against the previous weeks) would have caught it
  within hours; tracked as part of feature monitoring.
