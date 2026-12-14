- `sy-refunds` predates the house consumer runner: it polls with the client's autocommit (which
  commits what was polled, whether or not it was written) and inserts every refund with a serial
  id, no key. The gate exempts it in `tools/gate/allowlist.yaml`; exemptions go when the code
  complies.
- The runner (`consume.Run`, ADR 0002) commits a record only after its handler returned, and on
  revoke; after a crash or a replay the records since the last commit come again, so a sink must be
  idempotent: `refund_id` identifies a refund.
- The deployed `refunds` table holds 146 rows written twice (same `refund_id`), from November.
  Some orders also have two different refunds of the same amount in the same second: those are
  real (two of the same item).
- Rows are changed by ops steps, never by migrations; steps run after migrations unless they say
  `phase: pre`. A unique index cannot be built while the duplicates are there.
- `streamctl ops plan` prints what the next deploy runs against an environment, in order (pre-phase steps, migrations, the other steps), and `streamctl ops lint` checks the steps against the tree (docs/runbooks/ledger-review.md).
