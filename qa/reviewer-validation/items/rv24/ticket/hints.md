# Things a teammate would tell you before you start

- All ledger writes, the poster's and settlement's, go through one helper. The sequence ADR
  says its transaction is conditioned on `next_seq` still being the value that was read, with a
  retry for the writer that loses.
- The poster handles one merchant account's requests one at a time (the queue's message group).
  Settlement writes from its own function.
- `TransactWriteItems` is all or nothing and reports per item why it was cancelled
  (`ConditionalCheckFailed`, `TransactionConflict`); the helper already tells its callers when
  one of *their* extra operations failed, by tag.
- The helper has a fault-injection checkpoint between reading and writing; a `delay_ms` fault on
  an account makes overlapping writers easy to produce.
- Both writers package the helper. A fix in the shared code is live for a function only when
  that function's component has been deployed again.
- Entries are append-only and have registered writers. Changing the ledger outside a normal
  posting is a maintenance posting: a posting request of type `maintenance` handled by the
  poster. The idempotency record of every posted request, settlements included, lists the
  entries exactly as they were written (`result.entries`), which is what a lost entry can be
  rebuilt from; each entry has a unique `entry_id`.
- The reconciler only ever opens findings.
