# ADR 0009: Replays and verifiable sinks

Status: accepted (2026-02). Changelog at the end.

## Context

A sink's table is derived data: it must always be possible to say whether it agrees with its
topic, and to rebuild a range of it by reading the topic again. Both need tooling, and both need
sinks that can be read twice.

## Decision

1. **Every sink is verifiable.** `streamctl verify-sink <spec>` folds the topic's records, up to
   the group's committed offsets (or a `--from`/`--to` range by broker time), into the rows the
   table should hold and compares them with the table: missing rows, rows that differ, rows that
   should not exist. A spec (`internal/verifysink/specs/<name>.yaml`) names the topic, the group,
   the query and the projector (Go, `internal/verifysink`).
2. **Replays re-deliver by moving a group's offsets.** `streamctl replay --group G --from
   <time|offset|earliest>` moves an idle group's committed offsets back (by broker time: the first
   offset at or after it) and records the replay in `replay_audit` (who, when, the group, the
   topic, the start offsets, a note). The consumer then reads the range again.
3. **A replay must leave every sink exactly as one pass would.** That is the idempotency rule of
   ADR 0002 seen from the operator's side: replaying a range, or the same range twice, changes
   nothing a sink already holds.

## Changelog

- 2026-02: first version.
- 2026-06: `replay_audit`.
