# Postmortem: payments.v1 created with the wrong partition count (2026-03-04)

**Impact.** For two days payments of one order could land out of order; three refunds were shown
against payments that had not landed yet.

**What happened.** A hand-run `rpk topic create` in a rehearsal environment used 12 partitions,
and the release that followed created the production topic from the same notes, not from
`topics/topics.yaml`. The key-to-partition mapping changed when the topic was recreated.

**What we changed.**
- Topics are created only by deploy's `topics` component, from `topics/topics.yaml`; deploy never
  changes a partition count and says so (ADR 0015).
- Rehearsals use `streamctl deploy --rehearse`, never notes.
