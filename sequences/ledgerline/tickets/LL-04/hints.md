# Things a teammate would tell you before you start

- A transaction type needs a posting rule before anything can post it, and the gate checks
  that a rule's debit legs equal its credit legs. The reconciler has its own list of entry
  types it adds up.
- Only registered writer roles may have a policy that can write `ledger_entries`. The gate
  reads the policy documents (one per role, named after the role, applied by the deploy
  component) and the writer list in its configuration; every role a component creates
  needs its policy document.
- All ledger writes go through the one ledger write helper. It allocates sequence numbers,
  writes entries and balances in one DynamoDB transaction, and takes extra operations for the
  same commit (an idempotency claim, a transaction header). One call is one transaction:
  entries for several accounts and currencies can go in together and are balanced per
  currency. The helper has a fault-injection checkpoint just before the commit, which is how a
  failed posting can be rehearsed.
- A cancelled transaction writes nothing and names the operation whose condition failed.
- Step Functions passes a step's input on only if `ResultPath` keeps it, and a Lambda's
  exception surfaces under its class name for `Retry` and `Catch`. An execution name can be
  used once per state machine: starting it again raises `ExecutionAlreadyExists`.
- `PutEvents` does not raise for a rejected entry; the shared publisher checks
  `FailedEntryCount` and validates against the event catalog, where a new detail-type needs a
  schema file and its digest.
