# Platform facts on the pinned emulator (LocalStack Community 4.14.0)

Probes: `P<N>.py` in this directory, run in the dev stack's workstation as the builder identity
(`devstack.py sh sequences/newsdesk -- python3 /seq/testing/fact_probes/P1.py`). Each creates its own
`probe-*` resources and exits 0 when the fact holds. Run 2026-11-25.

| Fact | Result | Observed |
|---|---|---|
| P1 standard SQS: at least once, no guaranteed order | **partly** | A message received but not deleted is delivered again after the visibility timeout (receive count 2). Order: 5 runs of 10 messages all came back in send order, so reordering cannot be relied on to happen by itself. **Fallback used** (as the design gives): the graders deliver revisions out of order themselves (replaying captured publish events to `content-events` with the grader key). |
| P2 `PutObject` without a content type stores `binary/octet-stream` | holds | No `ContentType` -> `binary/octet-stream` even for a key ending `.html`; an explicit type is kept. |
| P3 a GSI read cannot enforce uniqueness | holds | Two items with the same index key are both stored; `ConsistentRead` on an index is refused (`ValidationException`). An index read right after a write already sees it here, so a query-then-write check fails only under concurrency; the ND-04 grader publishes concurrently, in several rounds. |
| P4 `Wait` on a timestamp needs a zone; a past time proceeds at once; a running execution's input cannot change | holds, stricter | Past time: `SUCCEEDED` in 0.3 s. `...Z` (with or without fractional seconds): waits, then succeeds. No zone: `FAILED` (`States.Runtime`, "not a valid ISO-8601 extended offset date-time"). **`+09:00` and `+00:00` offsets also fail on this emulator**: only the `Z` form is accepted, so times must be normalised to UTC `Z` before they reach the machine. Step Functions has no operation that changes a running execution's input. |
| P5 SNS filter on a string-array attribute matches any element; non-raw delivery wraps the body | holds | `{"tags": ["breaking"]}` passes `String.Array ["world","breaking"]` and `String "breaking"`, drops `String "world,breaking"` and arrays without the element. Raw delivery: body is the message, attributes arrive as SQS message attributes. Non-raw: body is the SNS envelope (`Type`, `Message`, `MessageAttributes`, ...). |
| P6 SES refuses an unverified sender | holds | Unverified: `MessageRejected`. `verify_email_identity` takes effect at once. After `delete_identity`: `MessageRejected` again. |
| P7 `Limit` is applied before the filter expression | holds | `Limit=20` with a filter read 20 items and returned 14 of the 20 that match, with a `LastEvaluatedKey`. |
| P8 `StartExecution` with a used name and different input fails | holds | Same name and same input while running returns the same execution; same name with other input, or after the first was stopped: `ExecutionAlreadyExists`. |

Other emulator behaviours the build relies on (checked while exploring, not design facts):

- Sent mail is readable at `GET /_aws/ses` (optionally `?email=<sender>`) through the credential proxy when the
  request is signed (any key the proxy knows). The repository's `tools/outbox.py` and the graders read it that way.
- S3 keeps `WebsiteRedirectLocation` on an object and returns it from `head_object`/`get_object`;
  `PutObject` honours `IfMatch` / `IfNoneMatch` (`PreconditionFailed`), also from the Lambda runtime (boto3 1.43).
- The Lambda runtime image (python3.11) has boto3 but no PyYAML.
- `create_deployment(stageName=..., variables=...)` replaces the stage's variables; `get_stage` of a missing
  stage is `NotFoundException`.
- An event source mapping is accepted for a queue whose visibility timeout is shorter than the function timeout.
- S3 multi-object delete (`DeleteObjects`, a POST) is not seen by deny-guard's `s3:DeleteObject` rule.
