# Postmortems

A postmortem follows every incident where customers were affected by something in our code,
configuration or operations, within five working days. It is blameless: it says what the system let
happen, not who typed what.

Each one has the same parts: summary, impact (with numbers), timeline (UTC, real time), what
happened, why it was possible, what went well, what we changed (with links to the change), and
open actions with owners.

| Date | Incident |
|---|---|
| 2025-06-17 | [Receivers rejected signed requests after a clock step](2025-06-17-clock-step-rejected-signatures.md) |
| 2025-08-29 | [JetStream ran out of disk on the jobs stream](2025-08-29-jetstream-disk-full.md) |
| 2025-10-14 | [API latency from an unbounded idempotency table](2025-10-14-idempotency-table-bloat.md) |
| 2025-12-02 | [A migration held a lock on deliveries for four minutes](2025-12-02-migration-lock.md) |
| 2026-01-09 | [A platform key leaked in a public CI log](2026-01-09-leaked-ci-key.md) |
| 2026-02-05 | [Test sends used against a customer's receiver](2026-02-05-portal-test-send-flood.md) |
