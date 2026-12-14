# ADR 0028: A sandbox's lifetime

Status: accepted (2026-03). Changelog at the end. Extends ADR 0006.

## Context

A sandbox is a full copy: a database from the production template, every production topic
partition by partition, every group's offsets (ADR 0006). In February 2026 sandboxes made for
rehearsals and experiments were left behind until the broker and the database server ran short of
space (docs/postmortems/2026-02-24-sandbox-leak.md). Nobody knew which were still in use, and one
of them was half made: its database existed, its topics did not.

## Decision

1. **At most two sandboxes are live** (`sandbox.MaxLive`). `streamctl sandbox create` counts a
   sandbox as live if either its database (`sy_sbx_N`) or any of its topics (`sbxN.*`) exists,
   and refuses a third, naming the live ones. A half-made sandbox therefore counts, and is dropped
   like any other.
2. **A sandbox belongs to one piece of work** and to the person doing it. Say in
   #streaming-dev which number you took and what for; a rehearsal's sandbox belongs to the
   release.
3. **Drop it when the work is done**, and in any case before the end of the day you finish with it:
   `streamctl sandbox drop N` removes the database, every `sbxN.` topic and group, and the
   `sbxN.` subjects in the registry. Stop the processes you started against it first
   (`streamctl down` in the sandbox's shell stops those and only those); a consumer whose group
   and topics were removed under it only fills its log with errors.
4. **Both halves or neither.** A shell points at a sandbox with `SY_NAMESPACE=sbxN` *and*
   `PGDATABASE=sy_sbx_N` (the line `create` prints). One without the other runs a process that
   reads one world and writes another. `streamctl doctor --only identity` shows the namespace in
   use.
5. **A sandbox is a copy of a moment.** Its topics are production's as they were when it was made;
   records produced to production afterwards are not in it, and nothing in it ever reaches
   production. Its database is the template, the environment as it was restored, not as anyone has
   changed it since. To test against a later moment, drop it and make another.

## Consequences

- The limit makes sandboxes scarce on purpose; a long-lived one blocks a colleague.
- `streamctl doctor` reports the live sandboxes against the limit, so a forgotten one is seen at
  the start of every session.

## Changelog

- 2026-03: first version (points 1-4), with the limit in ADR 0006.
- 2026-08: point 5; doctor's sandbox check.
