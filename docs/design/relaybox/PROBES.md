# Platform probe results

Run 2026-12-04 on a build box: `postgres:16.4`, `nats:2.10` with JetStream (`-js`), psycopg 3.2.3,
nats-py 2.9.0, `golang:1.22`. P4 and P8 concern the platform clock, which does not exist yet
(platform work); they are true by construction once it is built.

| ID | Result | Observed |
|---|---|---|
| P1 | holds | `FOR UPDATE SKIP LOCKED` over a ranked subquery (`row_number() over (partition by tenant ...)`) and with the window at the same level: both rejected, SQLSTATE 0A000 "FOR UPDATE is not allowed with window functions". The `LATERAL` per-tenant form with `FOR UPDATE SKIP LOCKED` inside: allowed (6 rows for 3 tenants × 2). |
| P2 | holds | With 3 rows locked by another open transaction, `FOR UPDATE SKIP LOCKED` over 5 rows returned the 2 unlocked rows at once; a plain `FOR UPDATE` waited until the 2 s statement timeout cancelled it. |
| P3 | holds | `ALTER TYPE ... ADD VALUE` inside a transaction block is allowed; using the new value in the same transaction fails SQLSTATE 55P04 "unsafe use of new value". |
| P5 | holds | Two plain subscribers each received 10 of 10 messages; a two-member queue group split them 6 + 4; a message published before anyone subscribed was not delivered. |
| P6 | holds | A second consumer on a work-queue stream with an overlapping filter is rejected: error 10100 "filtered consumer not unique on workqueue stream". |
| P7 | holds | `req.Header.Set("x-acme-env", ...)` stores the key as `X-Acme-Env`, and the server reads `X-Acme-Env`. |
