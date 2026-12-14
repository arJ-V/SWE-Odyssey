# Runbook: parity drift

`cdcctl verify-parity [--table T]` drains the stream, then compares the source and the warehouse
under the policy: key sets, then every column the warehouse keeps (hashed columns by hashing the
source's value with the settings in force; redacted columns are not compared). It lists rows at
the source not in the warehouse, rows in the warehouse not at the source, and values that differ.

- Values differ: a codec or a policy change; fix the code, then a `resync` op for the rows.
- Rows missing from the warehouse: the stream did not deliver them (publication membership, a
  skipped relation, a lost batch): check `cdcctl status`, `meta.applied_batches`.
- Rows in the warehouse not at the source: rows the shop deleted (deletes are not replicated, ADR
  0004) and rows that never came from the shop (see `docs/architecture.md`, "Before the bridge").
