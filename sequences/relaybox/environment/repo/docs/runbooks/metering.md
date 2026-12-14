# Runbook: metering and finance exports

Alert: `RelayUsageExportPending` (ticket, after 6 h): more than one closed day is waiting for
finance's acknowledgement.

`relay-meter` counts what each tenant is billed for from the dispatch log and replay attempts, closes
each platform day two hours after it ends, and sends each closed day to finance as one signed request
(ADR 0012).

## Look

```sh
relayctl usage lag                         # rows not counted yet; should be near zero
relayctl usage exports --from 2026-02-01   # each closed day: pending or acknowledged, attempts, last error
relayctl usage show --tenant T --daily     # one tenant's days
relayctl status                            # relay-meter running; who holds the meter lease
```

## Finance is not acknowledging

The export's `last error` says what finance answered:

- `client_error 401`: finance rejected the signature. The signing secret changed on one side only:
  `RELAY_METER_FINANCE_SECRET` must be the secret finance verifies with. Fix the secret, then wait:
  the next retry (at most an hour later) sends again.
- `server_error` or `transport_error`: finance's receiver is down. Nothing to do on our side; it is
  retried with backoff. Tell finance's on-call.

An export is the same bytes every time it is sent (its checksum is in `usage exports`), so finance
can ignore a second copy of a day it already has.

## The meter is behind

`usage lag` growing means `relay-meter` is not counting: check it runs and holds the `meter` lease
(docs/runbooks/singletons.md). It catches up by itself when it runs again: counting is from cursors,
and a day only closes once the log is counted past it.

## A customer disputes a bill

1. `relayctl usage show --tenant T --from D --to D --daily`: the counts by kind.
2. `relayctl fairness-report` and `relayctl deliveries list --tenant T` for the requests behind them.
3. Everything billed was sent: first attempts, retries, replays, releases, probes. If the customer's
   receiver logged fewer requests, ask for its logs with the `X-Relay-Delivery` ids; a receiver that
   timed out still received the request.

Closed days are never changed. A correction is a credit note from finance, not an edit of
`usage_days`.
