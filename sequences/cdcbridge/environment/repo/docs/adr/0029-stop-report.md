# ADR 0029: The bridge reports how it stopped

Status: accepted (2026-10)

## Context

After `cdcctl stop`, on call wants to know three things before anything else: did the bridge
finish its batch cleanly, where does the warehouse stand, and was the last error anything to
worry about. The answers were in three places: the end of `.cdc/bridge.log`, which grows without
bound and is interleaved with the bridge's start-up output; `meta.checkpoints`, which needs the
warehouse opened; and the process exit code, which nobody keeps.

The postmortem of the out-of-memory stop (`2025-06-bridge-oom.md`) found that the first twenty
minutes went on reading the log backwards to find whether the last batch had committed.

## Decision

When the bridge stops, it writes a stop report (`ShutdownReport.kt` in `modules/app`):

- **why it stopped** (`StopReason`): a signal (`cdcctl stop`, the host shutting down), the source
  restored under the warehouse (the refusal of runbook `on-call.md`), or an error;
- **what this run did**: batches, transactions and changes applied, and relations skipped;
- **where the warehouse stands**: the committed position and the position recorded as confirmed
  after the last batch, read from `meta.checkpoints`, and the last batch's id;
- **the first line of the error**, if there was one;
- **the run's uptime and the process id**.

The report is the bridge's last log line, and it is written to `.cdc/last-stop` as a properties
file, written beside it and renamed into place so a reader never sees half a file.
`cdcctl status --json` includes it as `last_stop`.

Rules:

1. **Positions come from the warehouse, not from the stream.** The report's positions are what
   the warehouse committed and recorded, read after the last batch, not what the stream had
   received. A report never claims more than the warehouse holds.
2. **A report describes one stop.** A bridge killed outright (`SIGKILL`, the out-of-memory killer,
   a fault point of ADR 0015) runs no code on its way out and writes nothing. `.cdc/last-stop`
   then describes an earlier stop, and its process id is not the id of the bridge that died.
   Compare its `pid` with `.cdc/bridge.pid` before trusting it.
3. **The report is information, not state.** Nothing reads `.cdc/last-stop` to decide anything.
   The bridge resumes from the slot and `meta.checkpoints` (ADR 0003) whatever the report says,
   and deleting the file changes nothing.

## Consequences

- After a clean stop, `cat .cdc/last-stop` answers the three questions without opening the
  warehouse. After a crash, the file holds the error, or is visibly older than the crash.
- The fault-point drill (runbook `failover-drill.md`) and `cdcctl simulate-failover` kill the
  process, so they leave no report of their own. That is expected, and it is the reason for
  rule 2.
- The report is written by `BridgeObservers.kt`, beside the metrics endpoint (ADR 0028). Neither
  writes the warehouse.
