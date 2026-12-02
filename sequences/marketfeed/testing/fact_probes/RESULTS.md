# Platform fact probes: results

Run in the dev stack's workstation (`devstack.py sh sequences/marketfeed -- python3 /seq/testing/fact_probes/P<N>.py`)
against LocalStack Community 4.14.0 (the pinned digest) with the builder key, on 2026-11-25.
Workstation and grader: boto3/botocore 1.35.99. Lambda runtime python3.11: boto3/botocore 1.43.127.
Each probe exits 0 when the fact holds, or when it does not hold on the emulator and the fallback
the repository uses is shown to work.

| Fact | Result | Observed |
|---|---|---|
| P1 | 25-item limit holds; `UnprocessedItems`/throttling **do not occur** on the emulator; **fallback holds** | A 26-item `BatchWriteItem` raises `ValidationException`. 40 full batches of 2 KB items returned 0 unprocessed items. Fallback (the design's "fault proxy", built as botocore hooks in the client factory, `common/faults.py`, driven by the `fault_drill` item of `settings`): under a drill a batch of 25 came back with part of it in `UnprocessedItems` and no exception, the withheld items were not written, and a throttled put raised `ProvisionedThroughputExceededException`. |
| P2 | holds | `Table.put_item` with a float raises `TypeError: Float types are not supported. Use Decimal types instead.`; Decimal and int are stored and read back as `Decimal`. |
| P3 | holds (with a caveat) | Versions are numbered 1, 2, 3; version 1's `CodeSha256` is unchanged by later publishes; a function configured with version 1 kept running it after two more publishes and ran version 3 only after `update_function_configuration`. Caveat: Community stores layers and the function's `Layers` list but does **not** unpack them under `/opt`; the repository's `runtime/layers.py` fetches the configured versions at cold start (`get_function_configuration` -> `get_layer_version_by_arn` -> `Content.Location`). The probe uses that loader. |
| P4 | holds | A route added after the stage's deployment answers 403 until `create_deployment`; then 200. |
| P5 | **does not hold**; fallback holds | SQS accepts `DelaySeconds=901` (and a queue with `DelaySeconds=901`). The design gives no fallback; the limit is enforced in the repository (`common/parity.py`, attached by the client factory to every SQS client): 901 raises `InvalidParameterValue ... DelaySeconds must be >= 0 and <= 900` before the request is sent, 900 is accepted. |
| P6 | holds | Keys `us#999999999`, `us#1700000000`, `us#2023-11-14T22:13:20Z`, `us#1790000000`, `us#86400` come back in string order; the last key is `us#999999999` while the latest instant is `us#1790000000`. Zero-padded epoch milliseconds sort by time. |
| P7 | holds | 30 versions of one item were delivered to the function in order; after one batch raised, its records (24 of them) were delivered again, in order. |
| P8 | **does not hold**; fallback holds | The functions' library default for DynamoDB is legacy mode with 10 attempts (26 s of backoff) before the throttling error surfaces; standard mode makes 3. Fallback from the design: the client factory pins the budget (`legacy`, `max_attempts=1`), with which the same write gave up after 2 attempts in 0.15 s. |
| P9 | holds | 600 items of 7 KB: the first scan page stopped at 150 items and the first query page at 150, each with a `LastEvaluatedKey`. The seeded `prices` (360 rows) and `products` (120 items) tables are each two pages. |

Other behaviour measured while probing (used by the build, recorded in the sequence README):

- EventBridge delivers the entries of **one** `PutEvents` call to an SQS target in no fixed order
  (three calls of 10 entries: all three scrambled); 60 single-entry calls made one after the other
  arrived in order. Rule -> SQS FIFO target with `SqsParameters.MessageGroupId` works.
- SQS FIFO + Lambda event source mapping: a message whose handler raises blocks its message group
  and is redelivered after the visibility timeout; other groups proceed; order within the group
  is kept after recovery.
- API Gateway request validators are enforced (body against the model, required query
  parameters), but only for `content-type: application/json`.
- The credential proxy drops a connection that is idle for 120 s: a synchronous Lambda invocation
  cannot run longer than that.
- DynamoDB writes cost 2.5 to 27 ms per item depending on host load (batch or single).
