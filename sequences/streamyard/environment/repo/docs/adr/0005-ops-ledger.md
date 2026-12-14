# ADR 0005: The ops ledger and releases

Status: accepted (2025-09). Changelog at the end.

## Context

Live state is more than the schema: topic configs, consumer group offsets, compatibility levels,
directory rows, a service paused during an incident. Changes made by hand from a laptop were
not reviewed, not repeatable in a sandbox, and not visible afterwards.

## Decision

1. **Every change to live state that is not a schema change is an ops step**:
   `deploy/ops/NNNN_<name>.yaml`, reviewed with the code, applied by `streamctl deploy` exactly
   once, in number order, and recorded in `ops_applied` (number, name, kind, phase, description,
   checksum, when). `streamctl ops list` shows the ledger: every step applied to this
   environment, and the tree's pending steps.
2. **Kinds.**

   | Kind | Fields | Does |
   |---|---|---|
   | `topic.config` | `topic`, `configs` | sets configs of a topic |
   | `topic.delete` | `topic` | deletes a topic |
   | `group.seek` | `group`, `topics`, one of `to_time` / `to_offsets` / `to: earliest\|latest` | moves an idle group's committed offsets |
   | `group.delete` | `group` | deletes a consumer group |
   | `registry.config` | `subject`, `compatibility` | sets a subject's compatibility level |
   | `sql` | `sql` | runs SQL in the step's transaction |
   | `go` | `op`, `args` | runs a registered operation of `internal/ops` through the tree's `sy-ops` |
   | `service.pause` / `service.resume` | `service` | stops `streamctl up` from starting a service, or lets it again |

3. **Phases.** Steps run after the migrations of the same deploy, unless they declare
   `phase: pre`, which runs them before the migrations (data a migration needs fixed first).
4. **Migrations change schema only** (`db/migrations/NNNN_*.sql`, checksummed in
   `db/migrations.sum`). Rows are written by ops steps, never by migrations.
5. **Steps are pruned after release.** Once a release that applied a step is out, the step file
   is removed from the tree; its number stays taken. Deploy refuses a step whose number is taken
   by another applied step or is at or below the highest applied step:

   ```
   deploy: ops step 0035_x: number 0035 is at or below the highest applied step 0041_y (streamctl ops list)
   ```

   An applied step's file is never edited.
6. **A release is an upgrade.** It is applied to an environment that already runs the previous
   release, with that release's live state. A step must work on that state, not on an empty
   database. Rehearse with `streamctl deploy --rehearse <previous ref>` (ADR 0006).

## Gate

`C3-ledger`: a retired topic needs a `topic.delete` step; no migration writes rows; every step
parses and has a known kind. `C4-migrations`: `db/migrations.sum` matches the migrations.

## Changelog

- 2025-09: first version.
- 2026-01: `phase: pre`.
- 2026-05: `go` steps and `internal/ops`.
- 2026-10: `service.pause` and `service.resume`.
