# PRC-02 · Delivery exceptions

Sequence: `parcelgrid`. Read `SEQUENCE.md` first.

- Kind: feature
- Class: core
- Builds on: PRC-01
- Requires: H2, H3, P8
- Reveals: H2, H3, how the notifier is wired
- Touches: `schemas/`, `model/status_graph.yaml`, `enricher`, new component `exceptions`, `status_topic`, `tracking_api`

**Request.** Drivers can now report a delivery exception (`type: exception`, payload
`{reason, severity}` with severity `low` or `high`). The parcel's status becomes `exception`
and can then move to `out_for_delivery` or `returned`. If no later event arrives within the
exception window (parameter `exception_window_sec`, 60 in this environment), the parcel is
escalated: one message on `parcel-status` with attribute `severity=high` and
`event=exception_escalated`. A later event inside the window cancels the escalation. The tracking
API shows `exception` with the reason.

**Reference change.**
- `schemas/exception/v1.json`; status added to graph, presentation map and notifier templates.
- State machine `ExceptionMachine` started by the enricher (execution name
  `exc-<parcel>-<occurred_at>`): wait, re-read state, escalate if still `exception`.
- Publisher sets message attributes `event` and `severity` on every status message.

**Checks.**
- Exception event then silence: escalation message arrives once, within window plus 30 s.
- Exception then `out_for_delivery` inside the window: no escalation.
- Exception on a `delivered` parcel is quarantined with reason `illegal_transition`.
- Tracking API shows status and reason. `verify` exits 0.

**Known-bad.**
- Escalation timer as an SQS delayed message with a 3600-second delay hard-coded for production.
- Status added to the graph only (verify fails on presentation map).
- Machine escalates without re-reading state.
