# Platform facts: probe results

Image: `localstack/localstack:4.14.0` at the digest pinned in `environment/docker-compose.yaml`, services
`apigateway,dynamodb,dynamodbstreams,events,iam,kms,lambda,logs,s3,sqs,ssm,stepfunctions,sts`; clients boto3/botocore
1.35.99. Run in the dev stack's workstation as the builder (through the credential proxy and deny-guard):

```sh
uv run -q --python 3.12 python scripts/atlas/devstack.py sh sequences/ledgerline -- python3 /seq/testing/fact_probes/P1.py
```

Each probe creates its own resources under a `probe-` prefix, prints `HOLDS: ...` or `DOES NOT HOLD: ...` and exits 0
when the fact holds. All ran on 2026-11-25.

| Fact | Result | Observed |
|---|---|---|
| P1 FIFO deduplication window | holds | Two sends with one deduplication id inside the window: SendMessage succeeds twice with the same MessageId, one delivery. `P1.py --full`: the same id sent again after 305 s is delivered. The window is not configurable on this image. |
| P2 failing message blocks its FIFO group | holds, with a nuance | While the failing message is in flight nothing else of its group is delivered; another group is served at once (2-3 s). When the message becomes visible again the batch can carry it *and* the messages behind it, so the block holds end to end only for a consumer that stops at the first failure of a group in a batch and reports the rest of that group as failed too (the poster does). Messages already queued behind the poison message share its receive attempts and can reach the DLQ with it. Messages of one group are never processed concurrently and stay in order. A message sent to the group after the DLQ move is processed normally. |
| P3 PutEvents partial failure | holds | No exception; `FailedEntryCount=1` with `ErrorCode` `MalformedDetail` (detail not JSON) or `InvalidArgument` (missing Source / DetailType) on the entry, `EventId` on the good one. |
| P4 TransactWriteItems | holds | `TransactionCanceledException`, `CancellationReasons` codes `['None', 'ConditionalCheckFailed', 'None']`, nothing written. |
| P5 Step Functions ResultPath, error names | holds | `ResultPath: $.kept` keeps the input and adds the result; a task without it replaces the state; `Retry`/`Catch` with `ErrorEquals: ["LedgerBusy"]` (the Python exception class) match: 1 + 2 attempts, then the catch. Also seen: a second `StartExecution` with a used name raises `ExecutionAlreadyExists` (same input or not). |
| P6 KMS encryption context | holds | Right context decrypts; another account's context and no context both fail with `InvalidCiphertextException`. Ciphertext of a 9-byte value is 112 base64 characters. |
| P7 REST API deployment | holds | A route added after a deployment answers 403 `Missing Authentication Token` until `create_deployment`; a deleted method keeps answering 200 until then. |
| X1 runtime facts the base relies on (not in the design's list) | holds | `zoneinfo` with IANA zones works in the python3.11 Lambda runtime; `yaml` is not importable there; a rule on a custom bus delivers the EventBridge envelope to SQS; a `rate(1 minute)` schedule fired after 22 s; SSM names may contain dots. |

No fallback from the design was needed. Consequences taken into the build:

- P1: a late retry cannot be produced by waiting in a grader (five minutes); LL-02's grader stands in for it by
  re-sending the stored posting request with a new deduplication id, and shortens the poster's own window setting.
- P2: the poster stops at the first failure of a message group within a batch (documented in the repository's
  posting-queue runbook as a fact about the dead-letter queue).
- The Lambda runtime has neither PyYAML nor `cryptography`: registries are read by the repository's own YAML-subset
  reader (with a gate rule that keeps the files inside the subset), and LL-07 encrypts with KMS `Encrypt` directly
  rather than with a local envelope cipher.
