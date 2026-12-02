# What a teammate would tell you first

- **A Kinesis-triggered function that raises gets its whole batch again**, and again, and the
  shard behind it waits until the batch succeeds or its records leave the stream. That is what
  stalled the depot: the enricher raises on a record it cannot decode.
- **Partial batch responses need two things.** The function returns
  `{"batchItemFailures": [{"itemIdentifier": <sequence number>}]}`, and the event source mapping
  has `ReportBatchItemFailures` in its function response types. With only the first, the answer
  is ignored and the invocation counts as a success, so a record reported as failed is silently
  dropped. The mapping is created in the enricher's deploy component.
- **Quarantine** is for records that can never be processed: they are sent to
  `quarantine-queue` with a reason and acknowledged. Illegal transitions already go there. A
  transient failure is not the record's fault and must be retried instead; the fault drill
  (`"drill": "fail_once"` in the payload) makes the first attempt to store an event fail that way.
- Writes are already idempotent by event key (same sort key, conditional state write), and the
  exception timer's execution name is derived from the event.
- The deploy identity may read the quarantine queue and put records on the stream, so a tool can
  move records from one to the other.
