# Capacity

The limits the system is built to, where each one is set, and what to do when one is near. A limit
here is changed in code, in the file named, by a reviewed change; never in the console and never in
the account by hand (the next deploy would put it back).

## Uploads and the pipeline

| Limit | Value | Set in |
|---|---|---|
| Size of an original | 64 MiB | `common/config.py` `MAX_ASSET_BYTES`; `413 too_large` |
| Parts of a multipart upload | 1-100, every part but the last at least 5 MB | `services/presign/validation.py` `MAX_PARTS` |
| A presigned upload is valid for | 900 s | `common/config.py` `UPLOAD_TTL_SEC` |
| A delivery link is valid for | 300 s | `common/config.py` `LINK_TTL_SEC` |
| Probe batch | 5 events; a message is retried one visibility timeout (60 s) later, three times, then parked in `ingest-dlq` | `deploy/components/ingest.py` |
| Renders at once | 2 (`mv-render`'s reserved concurrency) | `deploy/components/render.py` `MAX_CONCURRENT_RENDERS` |
| A throttled render | retried with full jitter, at most 8 s apart | `statemachines/rendition.asl.json` |

Rendering is the narrow part on purpose: two renders at a time keep a burst of uploads from taking
every Lambda slot the account has. A burst waits inside Step Functions instead of failing
(docs/architecture.md, "Rendering capacity"; docs/postmortems/2025-08-render-throttling.md). Before
raising `MAX_CONCURRENT_RENDERS`, check what else shares the account's concurrency: the probe, the
stream consumers and the APIs.

## Around the pipeline

| Limit | Value | Set in |
|---|---|---|
| Consumers of the `assets` stream | three (`mv-indexer`, `mv-edge`, `mv-webhooks`), batches of up to 100 changes | `deploy/components/_assets_stream.py`; ADR 0016, ADR 0019 |
| Search: documents read per search | 20,000 per tenant | `common/search_index.py` `MAX_DOCUMENTS` |
| Search: terms per asset | 200 | `services/indexer/terms.py` `MAX_TERMS` |
| Edge: a kept answer | at most 120 s, and never past its links' validity less 60 s; `404`/`410` 30 s | `services/edge/policy.py` |
| Share links per asset | 25 active; lifetime 300 s to 10 days, 3 days by default | `services/shares/rules.py` |
| Webhook endpoints per tenant | 10 | `services/webhooks/endpoints.py` `MAX_ENDPOINTS` |
| Webhook delivery | 8 attempts over about 11 hours, then `webhook-dlq` | `services/webhooks/queueing.py` |
| Export page | 25 assets per copy task; the function has 1024 MB and 300 s | `services/export/tasks.py` `PAGE_SIZE`, `deploy/components/export.py` |
| Exports kept | 21 days | `deploy/components/export.py` `KEEP_DAYS` |

A tenant with more documents than one search reads gets answers with `"complete": false`
(`services/indexer/query.py`); the index itself keeps every document. The answer at that size is postings (ADR 0016 explains why there are
none today), a decision of its own.

A fourth consumer of the `assets` stream is not added. AWS advises at most two readers per shard;
ADR 0019 records why a third was accepted. A new feature that follows the catalog reads what an
existing consumer already produces, or takes its changes from the pipeline.

## Tables

Every table is on demand (`deploy/support.py`, `ensure_table`): there is no provisioned throughput to
raise. What runs out first is a hot partition: tables keyed by tenant (`assets`, `search_index`,
`webhooks`, `analysis`) put a whole tenant on one partition key. A release step that rewrites every
record of a large tenant is written to work a page at a time (read a page, write it, go on), so
that the stream consumers and the customers' own requests keep up while it runs.

## Functions

Memory and timeout are set where each component creates its function
(`support.ensure_function(..., timeout=, memory=)` in `deploy/components/`). A function that needs
more is given it there, with the reason in the change. API Gateway stops waiting for a function
after 29 s whatever its timeout, so an API function that needs longer is doing work that belongs in a
machine or a queue; a queue consumer's timeout stays below the queue's visibility timeout.

## When a limit is near

Say which one, show the numbers (the function's or the action's own answer: `stats` actions, the
queue depths of `tools/queues.py`), and propose the change in the file named above. A limit that a
customer meets is also a support answer: account management tells the customer what the limit is,
not how close another customer is to it.
