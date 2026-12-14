# 2025-11-18: A runaway import function throttled every function in the account

| Severity | Duration | Services affected | Owning team | Commander |
|---|---|---|---|---|
| tier 1 | 47 min | payments, fraud, email, billing-export (and the merchant portal) | team-platform, with the merchant portal's team | platform on-call |

## Summary

The merchant portal's image import function, deployed by the portal's own pipeline and not managed in
this repository, consumes a queue of uploaded images. A merchant's bulk upload put close to two million
messages on that queue in twenty minutes. The function had no concurrency ceiling and its queue mapping
no maximum, so Lambda scaled it until it held the account's entire concurrency. Every other function in
the account was throttled for 47 minutes, among them payments' worker. Payment events waited in their
queue and none was lost; the portal's team redeployed the function with a ceiling, and the backlog
drained over the afternoon.

## Impact

- Payments' worker was throttled from 13:12 to 13:59. Payment events waited in the events queue; the
  oldest waited 41 minutes. Payments were confirmed late, not lost. Customers saw "payment pending"
  for up to 40 minutes.
- Fraud's chargeback handler and email's feedback handler were throttled; both retried and caught up
  within the hour.
- The import function wrote 2.3 TB of logs in four hours, into a log group with no retention, and called
  the portal's image service until it shed load.
- The month's Lambda and log cost for the account was about three times the usual.

## Timeline (UTC)

- **12:50** A merchant starts a bulk upload through the portal's API. The portal enqueues one message
  per image.
- **13:05** The import function's concurrency climbs steeply as Lambda adds pollers for the backlog.
- **13:12** The account's concurrency is exhausted. Invocations of every other function are throttled.
- **13:18** payments' alarm on the age of the oldest event pages team-payments on-call.
- **13:30** team-payments finds throttling, not errors, and pages platform on-call. Commander: platform
  on-call.
- **13:38** The account's concurrency metric points at one function outside this repository. The
  commander calls in the merchant portal's on-call.
- **13:50** The portal's team redeploys the function through its pipeline with a reserved concurrency
  well below the account's limit, and a maximum concurrency on its queue mapping.
- **13:59** Throttling of other functions stops. Payments' worker drains the events queue in 25 minutes.
- **14:25** Payment events are current. All clear for payments.
- **18:30** The portal's backlog is drained at the new ceiling.

## What went wrong

- **All functions share one concurrency pool.** Nothing reserved capacity for the functions that must
  always run, so the one with the biggest backlog took all of it.
- **The function and its queue mapping had no ceiling.** A queue consumer scales with its backlog; a
  backlog of two million is not something any consumer should scale to.
- **Functions were nobody's review.** Concurrency, timeouts and log retention were set by each
  application's pipeline. This repository managed only the roles of our functions, and nothing of the
  portal's.
- **The log group was created by Lambda on the first invocation**, with no retention, years before.

## What went right

- Payments' events queue held every event, and the worker processes events idempotently, so the late
  ones were applied once.
- The alarm on the age of the oldest message paged within six minutes of the throttling. An error-rate
  alarm would not have: throttled invocations of a queue consumer are retried, not failed.
- The portal's team fixed it through their pipeline in twelve minutes from being called in.

## Follow-ups

| Follow-up | State | Where |
|---|---|---|
| A house module for functions, with the code version, concurrency, log retention and per-message failures in code | done | `modules/lambda-function/v1.0`, ADR 0020 |
| Every queue consumer has a maximum concurrency; tier 0 and 1 functions reserve concurrency | done (rule); functions move as they change | ADR 0020, `docs/runbooks/lambda-functions.md` |
| Tier 1 services alarm on the age of the oldest message, not only on errors | done | `docs/runbooks/lambda-functions.md` |
| The merchant portal's functions follow the same rules in their pipeline | done (portal's team) | outside this repository |
