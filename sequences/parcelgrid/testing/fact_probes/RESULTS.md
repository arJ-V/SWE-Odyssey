# Platform fact probes: results

Image: LocalStack Community 4.14.0 (the digest pinned in `environment/docker-compose.yaml`), services
`apigateway,dynamodb,dynamodbstreams,iam,kinesis,kms,lambda,logs,s3,sns,sqs,stepfunctions,sts`, all reported
`available`/`running` by `/_localstack/health`. Probes were run inside the dev stack's workstation as the
builder identity: `devstack.py sh sequences/parcelgrid -- python3 /seq/testing/fact_probes/P<N>.py`
(exit 0 = the fact holds). Each probe creates its own `probe-*` resources and removes them.

| ID | Fact | Result | Observed |
|---|---|---|---|
| P1 | A Kinesis-triggered Lambda that raises gets the whole batch again and holds up its shard | **holds** | 7 invocations with the same batch `[a, poison, b]` in about 10 s; a record put later was not delivered until the function stopped raising, then `[a, poison, b]` and `[c]` were delivered |
| P2 | Partial batch responses need `ReportBatchItemFailures` on the mapping and a `batchItemFailures` answer | **holds** | without the setting the answer is ignored (1 invocation, nothing retried: the failed record is dropped); with it the retries start at the failed record (`[poison, b]`); `update_event_source_mapping` sets `FunctionResponseTypes` and `BisectBatchOnFunctionError` in place |
| P3 | TTL deletions are `REMOVE` stream records with a service principal in `userIdentity` | **does not hold** | no background expiry within 75 s (the sweeper is off without `DYNAMODB_REMOVE_EXPIRED_ITEMS`, which the fixed platform does not set); `DELETE /_aws/dynamodb/expired` deletes the item, but its `REMOVE` record has no `userIdentity` |
| P4 | SNS filter policies match message attributes unless the scope is the message body; without raw delivery the SQS body is an SNS envelope | **holds** | attribute-scope policy matched only the message with the attribute; `FilterPolicyScope=MessageBody` matched only the body field; raw delivery gives the published body plus SQS message attributes; otherwise the body is `{Type, Message, MessageAttributes, ...}` |
| P5 | A `Query` returns at most 1 MB per page; `Limit` is applied before a filter expression | **holds** | 30 items of 60 KB in one partition: the first page stopped at 18 items with a `LastEvaluatedKey`; `Limit=5` plus a filter that matches items 20..29 returned 0 items after scanning 5; `Scan` pages the same way |
| P6 | Items lacking the index key attributes are absent from a GSI | **holds** | only the item with both `GSI1PK` and `GSI1SK` was in the index; removing them took it out, adding them put another item in |
| P7 | A new stream mapping at `LATEST` sees nothing written before it was created | **holds** | none of 5 earlier writes were delivered; in addition the write made right after `create_event_source_mapping` returned was lost too (window under 0.5 s); a mapping recreated at `TRIM_HORIZON` replayed all 7 records |
| P8 | SQS message delay is at most 900 seconds | **does not hold** | `send_message(DelaySeconds=3600)` and the queue attribute `DelaySeconds=3600` are both accepted |

## Fallbacks used

- **P3** (fallback given in the design: "have the janitor tool that performs expiry tag its deletes, and treat
  that tag the same way"). The base ships `pg-janitor` (run by `tools/expire.py`), which marks a state item
  (`expired_by = ttl-janitor`) and then deletes it, so the `REMOVE` record's old image carries the mark.
  `docs/runbooks/retention.md` documents both forms (AWS's service principal and the janitor's mark) and
  says to treat them the same. PRC-08's reference recognises either.
- **P8** (no fallback given; handled as BUILD.md's general rule: enforce the behaviour in the repository so
  it becomes a house fact). `docs/adr/0006-waiting.md` states that nothing waits on a queue delay (SQS's
  900 s limit, production windows of hours) and that waits are Step Functions executions with their length
  in `config/params.yaml`; gate rule `H6-timers` fails on code that sets a queue delay. PRC-02's
  "SQS delayed message" known-bad fails on that rule and on behaviour (its hard-coded 3600 s never fires
  inside the 60 s window).

## Design probes (not ledger facts)

| Probe | Question | Observed |
|---|---|---|
| X1 | Do the stream records of one `TransactWriteItems` reach a Lambda in one batch? How soon does a `LATEST` mapping see writes? | 12 of 12 transactions (one delete + one update) arrived co-batched; first write seen 0.53 s after the mapping was created, the one at 0.01 s was lost |
| X2 | Step Functions `Wait` with `SecondsPath`, and `StartExecution` with a used name | a 6 s wait ran 6.6 s; same name + same input returns the same execution while it runs; a different input, or the same after it finished, raises `ExecutionAlreadyExists` |

Other observations made while building (recorded in the shared lessons file): the Lambda runtime has no
PyYAML; an event source mapping's `State` can read `Disabled` after an update although it keeps delivering;
`delete_stream` on a missing stream makes the next `create_stream` of that name a no-op.
