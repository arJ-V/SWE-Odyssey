# ADR 0006: fault drills for DynamoDB writes

**Status:** accepted

**Context.** In production DynamoDB pushes back under load in two ways that code has to be
written for. A `BatchWriteItem` call takes at most 25 requests, and when the table cannot take
all of them it does not fail: it succeeds and returns the ones it did not write in
`UnprocessedItems`, for the caller to send again. Single writes are refused with
`ProvisionedThroughputExceededException`; the SDK retries those a few times, with backoff, and
then raises. The emulated account never does either, so code that mishandles them passes every
test here and loses writes in production.

**Decision.** The client factory attaches fault hooks (`common/faults.py`) to every DynamoDB
client it builds. While a drill is active (the `fault_drill` item of the `settings` table) the
hooks produce those answers at the layer where the service would:

- `unprocessed_rate`: the share of `BatchWriteItem` calls in which some requests are withheld and
  returned in `UnprocessedItems`;
- `stuck_match`: requests whose key (`<partition key>|<sort key>`) contains this text are always
  withheld from batches and always throttled as single writes, like a part of the table that
  stays hot;
- `throttle_rate`: the share of write attempts answered with the throughput error. Each attempt
  is drawn separately, so the SDK's retries behave as they would against the service;
- `tables`: which tables the drill applies to; `expires_at`: when it ends by itself.

Withheld requests are really not written, and throttled attempts are really not sent. The hooks
count what they inject on the drill item. With no drill the hooks do nothing.

**Use.** `feedctl drill start|stop|status` (`docs/runbooks/fault-drills.md`). A change to anything
that writes to DynamoDB in bulk or from a stream should be exercised under a drill before it
ships. The hooks are part of the client factory; `feedctl verify` fails if the factory stops
attaching them.

**Related: production limits.** `common/parity.py` holds limits the service enforces and the
emulator does not, checked before a request is sent and raised as the service's own error. Today
that is the SQS message delay, which cannot exceed 900 seconds.
