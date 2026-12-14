# ADR 0012: Metering

Status: accepted (2026-01). Code: `internal/metering`, `cmd/relay-meter`. API: `Meter`
(`api/relay/v1/meter.proto`). Tool: `relayctl usage`.

## Context

Until 2025 finance billed from a monthly SQL export that counted deliveries in `succeeded`. That
billed a delivery that took five retries once and one that died after fifteen attempts never, and
missed replays entirely. Customers' contracts bill per request sent, whatever the receiver
answered.

## Decision

A tenant is billed for what relaybox sent on its behalf.

- **Source.** The dispatch log (ADR 0002) is the record of what was handed to a worker, one row per
  dispatch, and nothing that was decided not to be sent. Replays are sent outside the claim
  (`Admin.ReplayDelivery`, replay jobs), so they are counted from `delivery_attempts` of kind
  `replay`. Nothing else is billed: test sends from the portal and finance's own exports are not.
- **Counting.** `relay-meter` reads both sources after its cursors (`meter_cursors`) and adds to
  `usage_days`, one row per tenant and platform day (UTC; ADR 0007): first attempts, retries,
  replays, releases, probes, any other dispatch kind, and payload bytes. A cursor moves in the same
  transaction as the counts it covers, so a crash never counts a row twice or skips one.
- **Closing.** A day closes when the platform clock is past its end by the grace period
  (`RELAY_METER_GRACE`, 2 h) and the dispatch log is counted past it. A closed day never changes:
  a late row for it (only a clock moved back can make one) is counted on the next open day, and
  logged.
- **Export.** Each closed day becomes one document (tenants sorted, so the same day always has the
  same checksum) and goes to finance as one signed request through the `Sender`, event type
  `usage.day_closed` (ADR 0003). Finance verifies it with the released Python SDK. Until finance
  answers 2xx the export is retried with backoff (1 min doubling, at most 1 h).
- **One meter.** `relay-meter` runs while it holds the `meter` lease (ADR 0010); a standby takes
  over within seconds.

A tenant reads its own usage with `Meter.GetUsage` (or the portal's usage page); exports are the
platform's (`Meter.ListUsageExports`, `relayctl usage exports`).

## Alternatives considered

- **Bill from `succeeded` deliveries.** What finance did before. It bills the outcome, not the work: a
  delivery retried five times costs us five requests and the customer would pay for one.
- **Count in the worker, per attempt.** Exact for attempts, but attempts are recorded after the fact by
  many processes, and a crash between sending and recording loses the count. The dispatch log is written
  in the claim's transaction.
- **A nightly SQL job.** Simple, but a day's bill would change every time someone re-ran it, and nothing
  would say a day was final.

## Consequences

- What counts as billable follows the dispatch log's rule. A change that dispatches something
  twice bills it twice, and a delivery that is not sent must not get a log row (ADR 0002).
- A dispatch kind the meter does not know is counted under `other` and still billed, so a new kind
  is never free by accident. Name it in `internal/metering` when it is added.
- `relayctl usage lag` shows how far behind the meter is; `RelayUsageExportPending` alerts when
  finance stops acknowledging (deploy/alerts.yaml).
