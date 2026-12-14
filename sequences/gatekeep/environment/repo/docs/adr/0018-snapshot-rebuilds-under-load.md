# ADR 0018: Snapshot rebuilds under load

Status: accepted (2026-02; records what the release of 2025-11-17 taught,
`docs/postmortems/2025-11-17-snapshot-rebuild-stalled.md`)

## Context

ADR 0001 says what a snapshot is and when it is rebuilt. It does not say what happens when a
rebuild is slow. On 2025-11-17 a migration waited for a lock on a table the snapshot reads, every
rebuild queued behind it, and for 26 minutes no deploy reached the gateway. A gateway restarted in
that window had no snapshot at all.

## Decision

**A rebuild is one at a time, and the old snapshot serves until the new one is whole.**
`crates/gk-gateway/src/listen.rs` takes a lock for each rebuild, loads every table
(`gk_core::db::load`), builds policy and limiters, then installs the result in one swap. Requests
never wait for a rebuild: they read `snapshot::current()`, which is the last one installed. A
rebuild that fails installs nothing and is logged (`snapshot: rebuild failed: ...`).

**Every notification is a rebuild.** `NOTIFY gk_config` is sent at the end of each data component
of `gatectl deploy` and by every console write (ADR 0011). Notifications that arrive during a
rebuild wait their turn; none is dropped, because each may carry a change the previous rebuild did
not see. A slow rebuild therefore delays a deploy by its own time multiplied by the notifications
queued behind it. That cost is accepted: coalescing would need the gateway to know which change
each notification stands for, and it does not.

**The first snapshot is retried, not skipped.** At start, `listen::run` retries the first rebuild
every second until it succeeds. Until then the gateway has generation 0, which holds no routes, and
answers nothing usefully. A gateway is put in service only once `GET /admin/snapshot` reports a
generation above 0 (runbook database.md).

**The snapshot's queries are plain reads of whole tables.** They take no locks of their own beyond
a reader's, and they never join the audit schema. Anything that would make a rebuild depend on the
size of the traffic (access records, audit entries) does not belong in it.

## Consequences

- A migration that takes a table's exclusive lock blocks every rebuild until it commits, and in
  Postgres also every read queued behind its wait. Operators keep no transaction open on
  production, and a release whose migration alters a table the snapshot reads is rehearsed first
  (`gatectl deploy --rehearse`, runbook local-dev.md).
- `GET /admin/snapshot`'s `generation` is the only proof a change has reached the gateway; a deploy
  that "finished" without moving it has not (runbook incident-response.md).
- The time a rebuild takes is the floor under every emergency push (ADR 0011).
