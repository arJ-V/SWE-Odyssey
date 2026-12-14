# Changelog

What changed in the code, release by release, newest first. Releases are named by year and month.
What a release changed in stored data is recorded per environment by its release steps
(`bin/mvctl ops list`, ADR 0011), not here.

## Unreleased

Added:

- The tenant console's API, `AdminAPI` on `mv-admin`, with the audit trail (table `audit`), and the
  `mvctl tenants|contracts|keys|watermarks` commands that call it (ADR 0015).
- The customer portal's API, `PortalAPI` on `mv-portal`, and the hook through which other components
  add routes to it (docs/portal-api.md, ADR 0021).
- Search: `mv-indexer`, the table `search_index`, `GET /search` (ADR 0016).
- The edge cache: `EdgeAPI` on `mv-edge`, the table `edge_cache` (ADR 0017).
- Share links: `ShareAPI` on `mv-shares`, the table `shares`, the owner routes on the PortalAPI.
- Tenant exports: `ExportMachine` on `mv-export`, the bucket `mv-exports` (ADR 0018).
- Tenant webhooks: `mv-webhooks`, the table `webhooks`, the queues `webhook-deliveries` and
  `webhook-dlq`, the routes on the PortalAPI (ADR 0019).
- Usage report and billing files: `mv-billing`, the bucket `mv-reports` (ADR 0020).
- Media analysis: `mv-analyze`, the table `analysis`, two routes on the PortalAPI.
- The Python SDK (`sdk/python/`, ADR 0024) and the scripts `tools/audit_export.py`,
  `tools/tenant_report.py`, `tools/replay_webhooks.py`.
- The stream of the `assets` table, which search, the edge and webhooks follow.
- docs: the API reference, ADRs 0021-0026, operating runbooks, postmortems, the glossary.

## 2026.02

Changed:

- Webhook deliveries (pilot): retries wait on a growing schedule with jitter, an endpoint that keeps
  failing is disabled, queue messages are pointers, and replays keep the event's id
  (docs/postmortems/2026-02-webhook-retry-storm.md).

## 2026.01

Changed:

- docs/runbooks/key-rotation.md: keys are rotated by KMS's automatic rotation and a key that has
  encrypted anything stays enabled (docs/postmortems/2026-01-kms-key-disabled-staging.md).

## 2025.11

Changed:

- Tenant exports are no longer assembled by hand on a workstation; until `ExportMachine` ships, an
  export is run in pieces and checked file by file before it is handed over
  (docs/postmortems/2025-11-export-filled-disk.md).

## 2025.08

Fixed:

- `RenditionMachine` retries a task the Lambda service refused (throttling, service errors) with a
  capped, jittered backoff, so a burst of uploads waits instead of failing
  (`statemachines/rendition.asl.json`; docs/postmortems/2025-08-render-throttling.md).

## 2025.05

Fixed:

- The probe reports each failing message on its own (partial batch response), and an error reading
  an object's drill switches no longer stops its upload (`services/probe/handler.py`,
  `common/drills.py`; docs/postmortems/2025-05-probe-crash-loop.md).

## 2025.03

Changed:

- API stages are published on purpose: each API component carries `REVISION`, and a deploy publishes
  only when it changes; routes are brought in line instead of re-created (ADR 0008,
  `deploy/support.py`; docs/postmortems/2025-03-half-published-api-stage.md).
