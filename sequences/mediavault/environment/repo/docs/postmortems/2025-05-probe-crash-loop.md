# 2025-05: a narrowed role made every probe run fail

Severity 1. 52 minutes. Production.

## What happened

- 09:10. A change narrowed the roles of the pipeline's functions to the calls each one makes, and was
  deployed. `iam/mv-probe-role.json` lost `s3:GetObjectTagging`: a reviewer had read the probe's
  handler, which does not call it, and not `common/drills.py`, which does.
- 09:11. Every upload's storage event reached `mv-probe`, which read the object's tags for drill
  switches before recording anything. The read was refused, the error escaped, and the message went
  back to `ingest-queue`. Each message was tried three times, a visibility timeout apart, and parked
  in `ingest-dlq`.
- 09:11-10:03. Every new upload stayed in `uploaded`. Nothing failed visibly: the probe's log showed
  `AccessDenied` on a call that had nothing to do with the upload.
- 09:48. A customer asked why nothing it uploaded since nine was processed. On call followed
  docs/runbooks/ingest-dlq.md: the dead-letter queue held several hundred events, and the probe's log
  named the refused call.
- 10:03. The grant was restored and `ingest` deployed again. The parked events were sent again per
  asset with `tools/replay_notification.py`, oldest first; the probe worked through them at its usual
  pace.

## Why

- Drill switches are read on the probe's path for every upload, so a drill-only call could stop every
  upload. A switch that is almost never set had the power to stop the pipeline.
- The role was narrowed from reading one file. The calls a function makes include those of the shared
  modules it imports.
- Nothing in the deploy checked a role against the calls of its function; LocalStack-based
  development environments do not enforce policies, so the change worked everywhere it was tried.

## What we changed

- `common/drills.py` `tags()` treats an error reading tags as "no drill switches": a drill can fail to
  apply, it can no longer stop an upload.
- The probe's grant is back (`iam/mv-probe-role.json`, `ReadUploads`).
- The probe reports a message that fails on its own (partial batch response,
  `services/probe/handler.py`), so one bad event no longer holds back the four that share its batch.
- Every feature added since compares its role with the calls its code makes in its own tests
  (ADR 0025, "Statics are tests too").

## Still open

- The roles of the original pipeline functions have no such test. Owners: the pipeline's maintainers.
