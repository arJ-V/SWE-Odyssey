# Things a teammate would tell you before you start

- A request's identity is `{merchant_id}:{client_ref}` and nothing else. The design (the
  idempotency ADR) says the first posting writes that key with a conditional put and a repeat
  returns the stored result, and that the queue's deduplication id is derived from the same
  key.
- An SQS FIFO queue drops a repeated deduplication id only for five minutes after the first
  message; that window is fixed. A retry after it is delivered again.
- `TransactWriteItems` is all or nothing and tells you which item's condition failed
  (CancellationReasons). The ledger write helper takes extra operations for the same commit and
  reports the tag of the one whose condition failed. A key written outside the transaction
  survives a failed posting and turns the retry into a "repeat" that never posts.
- A message that keeps failing blocks the later messages of its account until it is in the
  dead-letter queue, and those may end up there with it. A replayed message is subject to the
  queue's five-minute window like any other.
