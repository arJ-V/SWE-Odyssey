# Platform fact probes: results

Image: LocalStack Community 4.14.0 at the digest pinned in `environment/docker-compose.yaml`, services
`apigateway,dynamodb,iam,kms,lambda,logs,s3,sqs,stepfunctions,sts`, reached through the credential proxy
and deny-guard exactly as in a trial (dev stack). Run with

```sh
uv run -q --python 3.12 python scripts/atlas/devstack.py sh sequences/mediavault -- python3 /seq/testing/fact_probes/P1.py
```

A probe exits 0 when the fact holds as the design states it.

| Fact | Result | Observed | Consequence |
|---|---|---|---|
| P1 keys in S3 event notifications are URL-encoded, spaces as `+` | **does not hold** (half) | Keys are percent-encoded, but a space arrives as `%20` and `+` as `%2B`; `unquote` and `unquote_plus` give the same result | Design fallback: the relay function `mv-notify` (S3 -> Lambda -> `ingest-queue`) re-encodes each key the way S3 does in production (`quote_plus`, `/` kept). The system therefore sees `+` for spaces; MV-01's grader also delivers events in that format itself |
| P2 a multipart ETag is not the MD5 and ends in `-N` | holds | 5 MB + 4 bytes in two parts: ETag `30dc...8544-2`; single PUT of the same bytes: ETag = MD5 `de62...54b6` | none |
| P3 notifications can arrive twice; multipart completion has its own event name | holds (event name); duplicates never occur spontaneously | `ObjectCreated:Put` and `ObjectCreated:CompleteMultipartUpload`, exactly one event per upload | Design fallback: graders deliver the event a second time (to `mv-probe`, grader-only key) |
| P4 versioned delete adds a delete marker; versions remain | holds | 2 versions + 1 delete marker, GET -> `NoSuchKey`, `DeleteBucket` -> `BucketNotEmpty`, empty only after deleting by version id | none |
| P5 a Map state fails as a whole unless the iterator catches | holds | Without a catch the execution is `FAILED`; with a catch in the iterator it succeeds with a per-item status | none |
| P6 state machine input and output are limited to 256 KB | **does not hold as stated** | `StartExecution` accepts 300 KB of input; the execution then fails with `States.DataLimitExceeded` when the first state returns (the limit is enforced on state results, after tasks have run) | Design fallback: `common/sfn.py` measures the input and refuses to start an execution over 256 KB (`InputTooLarge`), which is where AWS refuses it |
| P7 a presigned URL is valid only with the signed headers; KMS objects need SigV4 | **does not hold** | S3 on this image checks nothing about a presigned URL: a tampered signature, a link 2 s past a 1 s expiry and a PUT without its signed headers all answer 200. A SigV2 link to a KMS-encrypted object answers 403, but the refusal comes from the trial's credential proxy (`Credential blocked by the LocalStack guard`), which refuses every legacy-signature link signed by a role session, encrypted object or not | No fallback in the design. Built as: (a) the 403 for legacy-signature links is the platform fact MV-06 rests on (botocore's default S3 presigner is SigV2, so an ad hoc client produces such links); (b) the content type comes with the link (`response-content-type` is honoured); (c) expiry and signed headers are graded on the link's own parameters (`X-Amz-Expires=300`, `X-Amz-SignedHeaders=host`); (d) the KMS grant is a house rule checked by the gate (`H6-key-grants`) and on the live role policy. See README "Deviations" |
| P8 a used execution name is refused with `ExecutionAlreadyExists` | holds | After the first run ended, the same name is refused with different input and with the same input alike. While the first run is still running, the same name with the same input returns the running execution | none |

Other facts established while probing (not in the design's list, used by the build):

- An execution throttled by a function's reserved concurrency fails with error `Exception` / cause
  `Rate Exceeded.` when the Task's resource is the function ARN, and with `Lambda.TooManyRequestsException`
  when it is `arn:aws:states:::lambda:invoke`. The machine uses the latter and retries it.
- `x-amz-tagging` on a presigned PUT is honoured (drill tags at upload); `response-content-type` on a
  presigned GET is honoured.
- A REST API stage keeps serving its deployment; `create_deployment(..., variables={"revision": ...})`
  stores stage variables that `get_stage` returns (used for API publishing by revision).
- Under heavy host load the emulator sometimes cannot start a Lambda container: a Step Functions task then
  fails with `Lambda.ServiceException` ("Could not start new environment"). The machine retries it together
  with throttles, with a capped, jittered backoff (`MaxDelaySeconds`, `JitterStrategy` are accepted).
