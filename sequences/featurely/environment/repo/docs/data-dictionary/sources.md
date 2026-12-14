# Sources

The five sources of the landing area (ADR 0005, docs/landing.md): four event services and the
accounts service. Each field is described as the source's landing contract (`docs/contracts/`) and
the ingest code define it. Allowed values of an enum field are the contract's `enum`, not repeated
here: `bin/featctl contracts show SOURCE` prints them.

"Kept as" says where ingest puts the field in the offline store: a column of `raw.events`, of
`raw.account_owners`, or "not kept" (the field stays in the batch file only). Ingest keeps the fields
the store's features, handlers and readers use (`featurely/offline/ingest.py`, `COLUMNS`).

## Manifest lines

One line per landing in `<source>/manifest.jsonl`, appended by the producer after the batch file is
written.

| Field | Type | Meaning | Kept as |
|---|---|---|---|
| `seq` | int | The producer's batch sequence number for the source. Assigned by the producer; file order and `seq` order can differ (a retried upload) | `raw.batches.seq` |
| `batch_id` | string | The batch's id and its file's name, `batches/<batch_id>.jsonl`. Producers name batches `<source>-<yyyymmdd>-<hhmm>`; the store treats the id as opaque | `raw.batches.batch_id`, `raw.events.batch_id` |
| `landed_at` | epoch ms | When the line was appended. Never decreases down a manifest. A batch is known from the millisecond after it (ADR 0002) | `raw.batches.landed_at` (of the batch's first landing) |
| `events` | int | Events the producer put in the batch | `raw.batches.events` |

A redelivery is a later line with the same `seq` and `batch_id` (ADR 0005). Each source's directory
may also hold `erasures.jsonl`, the tombstones erasure leaves when it rewrites a batch file
([artifacts.md](artifacts.md#erasure)).

## Fields every event has

| Field | Type | Meaning | Kept as |
|---|---|---|---|
| `event_id` | string, `e` + 12 hex digits | The producer's id for the event | `raw.events.event_id` |
| `type` | string, enum | The event type (per source, below) | `raw.events.type` |
| `customer_id` | string | The customer profile the event is about: an owner, a member profile or a test account. For the accounts source, the member profile | `raw.events.customer_id` |
| `time_ms` | epoch ms | When the event happened, by the producer's clock. A batch can carry events much older than itself (a producer catching up after an outage) | `raw.events.time_ms` |

## orders (the order service, contract owner `order-platform`)

Two event types. A cancellation is an event of its own, later than its order; the `order_placed`
event stays.

| Field | Types | Type | Meaning | Kept as |
|---|---|---|---|---|
| `order_id` | both | string, `o_NNNNNNN` | The order. A cancellation carries its order's id | `raw.events.order_id` |
| `zone_id` | both | string, `z_<area>_<nn>` | The delivery zone. A cancellation repeats the order's | `raw.events.zone_id` |
| `amount_minor` | both | int >= 1 | The order's amount in minor units. A cancellation repeats it | `raw.events.amount_minor` |
| `items` | `order_placed` | int >= 1, optional | Line items in the order | not kept |
| `order_time_ms` | `order_cancelled` | epoch ms | When the cancelled order was placed. The contract's rule `cancel-after-order`: `order_time_ms <= time_ms` | `raw.events.order_time_ms` |
| `reason` | `order_cancelled` | string, enum | Why the order was cancelled | `raw.events.reason` |

`time_ms` of an `order_placed` is when it was placed; of an `order_cancelled`, when it was
cancelled. `stg.orders.order_time` gives the placing time for both.

Read by: `customer_avg_basket_30d@1` (placed orders' amounts), `customer_days_since_last_order@1`
and `@2`, `zone_orders_today@1` (its handler, `featurely/stream/handlers/`), the contracts report.

## refunds (the refunds service, contract owner `payments`)

| Field | Types | Type | Meaning | Kept as |
|---|---|---|---|---|
| `refund_id` | `refund_issued` | string, `r_NNNNNN` | The refund | not kept |
| `order_id` | `refund_issued` | string, `o_NNNNNNN` | The refunded order | `raw.events.order_id` |
| `amount_minor` | `refund_issued` | int >= 1 | The amount refunded, part or all of the order's, in minor units | `raw.events.amount_minor` |
| `reason` | `refund_issued` | string, enum | The reason the refunds service gives for the refund | `raw.events.reason` |

`time_ms` is when the refund was issued, hours to days after the order. A partial refund is one
refund.

Read by: `customer_refunds_90d@1`, the contracts report.

## sessions (the app, contract owner `mobile`)

| Field | Types | Type | Meaning | Kept as |
|---|---|---|---|---|
| `session_id` | `session_started` | string, `s_NNNNNNN` | The app session | not kept |
| `platform` | `session_started` | string, enum | The app the session was started in | `raw.events.platform` |

`time_ms` is when the session started. Read by: `customer_sessions_30d@1`.

## support (the support desk, contract owner `care-tooling`)

| Field | Types | Type | Meaning | Kept as |
|---|---|---|---|---|
| `ticket_id` | `ticket_opened` | string, `t_NNNNNN` | The ticket | not kept |
| `topic` | `ticket_opened` | string, enum | The topic the customer picked when opening the ticket | `raw.events.topic` |

`time_ms` is when the ticket was opened. Read by: `customer_support_tickets_90d@1`.

## accounts (the accounts service, contract owner `identity`)

Membership changes of family plans (ADR 0012). No feature is computed from them; the store reads
them to know which account a profile is on (`featurely.entities`).

| Field | Types | Type | Meaning | Kept as |
|---|---|---|---|---|
| `customer_id` | all | string, `c_NNNNNN:<n>` | The member profile the change is about | `raw.events.customer_id` |
| `owner_id` | all | string, `c_NNNNNN` | The owner whose plan the change names: the plan the profile joins (`member_added`, `member_moved`) or leaves (`member_removed`) | `raw.account_owners.owner_id`, by batch and event |
| `reason` | `member_removed`, `member_moved` | string, enum | Who asked for the change, or why | `raw.events.reason` |

`time_ms` is when the change took effect. A member profile keeps the id it was minted with,
`<owner>:<n>` of the owner it was created for, whatever plan it is on later; ids are never reused.
The directory applies changes in the order they happened (event time, then event id), as known at a
moment (ADR 0012).

Read by: `featurely.entities` (the directory), and through it the readers that present accounts.

## Columns of `raw.events` no source has

`raw.events` has one set of columns for every source; a column a source's events do not carry is
NULL for them (`zone_id` for refunds, `platform` for orders, and so on). The staging views select
each source's own columns ([offline-store.md](offline-store.md#staging-views-stg)).
