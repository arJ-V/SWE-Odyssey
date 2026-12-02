# Platform fact probes: results

Run on the dev stack (LocalStack Community 4.14.0 at the pinned digest, services
`apigateway,dynamodb,iam,kinesis,kms,lambda,logs,s3,sqs,sts`), as the builder, with
`devstack.py sh sequences/auditlake -- python3 /seq/testing/fact_probes/P<N>.py`.

| Fact | Holds | Observed |
|---|---|---|
| P1 logs subscription payload | yes, with a quirk | The subscriber Lambda receives `{"awslogs": {"data": base64(gzip(JSON))}}`; the JSON has `messageType: DATA_MESSAGE`, `logGroup`, `logStream`, `subscriptionFilters` and `logEvents: [{id, timestamp, message}]` (ids are counters as strings). The emulator never sends a `CONTROL_MESSAGE` by itself. Quirk: with a filter on a function's own `/aws/lambda/<fn>` group, the first invocation of every new execution environment loses its log lines (CreateLogStream fails inside LocalStack: `'dict_values' object is not subscriptable`), so P1.py as first written (three invocations, three lines expected) saw two. |
| P2 Kinesis redelivery | yes | A batch whose invocation raised was delivered again with the same records and sequence numbers (three attempts observed with `MaximumRetryAttempts=5`). |
| P3 object versions | yes | After an overwrite and a delete, `GetObject` without a version answers `NoSuchKey`, both earlier versions are readable by version id, and only a delete by version id removes one. |
| P4 KMS encryption context | yes | `Decrypt` with another context or none fails with `InvalidCiphertextException`. |
| P5 1,000 keys per page | yes | 1,040 objects: `list_objects_v2` and `list_object_versions` return 1,000 entries and `IsTruncated`. |
| P6 Lambda response limit | yes | 5 MB is returned; 7 MB fails with `Function.ResponseSizeTooLarge` (limit 6,291,556 bytes). |
| P7 gzip members | yes | `gzip.decompress` returns both members; a single `zlib.decompressobj` stops after the first with `eof` set and the rest in `unused_data`. |
| P8 conditional put | yes | 16 writers at once: 1 wins with `attribute_not_exists`, 16 of 16 "win" with read-then-put. Two concurrent invocations of one function run in two execution environments. |

## Consequences taken

- P1: the three sample services do not print audit lines to stdout. `common/audit.py:log()` writes them with
  `logs:PutLogEvents` to a dedicated group per service (`/auditlake/<service>`, stream `audit`), which the
  `log_forwarder` component creates before it puts the subscription filter; delivery on that path lost nothing in
  repeated runs. Control messages are part of the forwarder's documented contract (as on AWS) and are exercised by
  invoking `al-forwarder` with one.
- P6: the limit is real here, but API responses are capped far lower by the design anyway (AL-03: 1 MB per page).
