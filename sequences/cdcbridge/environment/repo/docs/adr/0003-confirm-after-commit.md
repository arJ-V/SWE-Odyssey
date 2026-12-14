# ADR 0003: Confirm after commit

Status: accepted (2024-02)

## Context

A logical replication slot releases WAL up to the position its consumer confirms (the flush
position), and a slot never moves backwards: what is confirmed is never sent again.

## Decision

The bridge confirms a position to the source only when everything up to it is committed in the
warehouse. Concretely:

- the bridge applies a batch of whole transactions in one warehouse transaction, which also writes
  `meta.checkpoints` (the committed position) and `meta.applied_batches`;
- after that commit returns, `apply/Confirmer.kt` reports the batch's last commit position as
  flushed and applied, and nothing else does (`G2-confirm-path`);
- on start the bridge resumes from the slot's confirmed position and skips transactions at or
  before the warehouse's committed position.

A bridge killed at any point therefore loses nothing (the source still has whatever was not
confirmed) and duplicates nothing (what was committed but not confirmed is skipped).

## Consequences

While a large batch is applied, the source retains its WAL. Batches are bounded
(`CDC_BATCH_TXNS`, `CDC_BATCH_CHANGES` in `deploy/bridge.env`).
