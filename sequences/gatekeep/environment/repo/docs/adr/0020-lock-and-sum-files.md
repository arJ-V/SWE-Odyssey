# ADR 0020: Lock and sum files

Status: accepted (2026-02; records the rule adopted after the blocked release of 2025-07,
`docs/postmortems/2025-07-22-cargo-lock-merge.md`)

## Context

Four files in this repository record hashes or resolutions of other things rather than being
written for their own sake:

| File | Records | Written by | Checked by |
|---|---|---|---|
| `Cargo.lock` | the resolved version and checksum of every dependency | `cargo`, offline against the vendored set | the release pipeline's `--locked` build (ADR 0009) |
| `gate/build-inputs.sum` | the sha256 of each release build input, `Cargo.lock` among them | the platform team | `gatectl verify` (`C6-build-inputs`) |
| `policies/bundles.lock` | the sha256 of every deployed bundle version | `gatectl policy lock` | `gatectl verify`, and `deploy` (ADR 0003) |
| `db/migrations.sum` | the sha256 of every migration | `sha256sum`, one line per new file (`db/README.md`) | `gatectl verify` (`C2-migrations`) |

Git merges text. A conflict in any of these files is a conflict between two computations, and a
hand-resolved one is a third value that neither side computed.

## Decision

**A lock or sum file is never merged by hand.** After a merge, its content is produced again from
its sources by the tool in the table, and the result is reviewed as a diff against the target
branch:

- `Cargo.lock`: take the target branch's file, then repeat the change's own resolution
  (`cargo update -p <crate> --precise <version> --offline`) against the vendored set. A version
  that is not vendored does not exist for the pipeline (ADR 0009); asking the platform team to
  vendor it is part of the change.
- `gate/build-inputs.sum`: the platform team recomputes it; a change that needs it is theirs to
  approve.
- `policies/bundles.lock`: entries are only ever added. Take both sides' entries; if both sides
  added the same bundle version, one of them renumbers its file first (a version never changes,
  ADR 0003).
- `db/migrations.sum`: likewise only added to. Two branches that took the same migration number
  cannot both merge: the later one renumbers its migration (numbers are never reused, `db/README.md`)
  and adds its line again.

**A change touches these files only for its own reason.** A diff that reorders, reformats or
"tidies" a lock file is refused in review: it makes the next merge conflict for nothing.

## Consequences

- `gatectl verify` passing on a workstation is necessary, not sufficient: it does not run the
  pipeline's offline vendored build. A lock change is ready when the pipeline has built it.
- Renumbering is cheap before a merge and impossible after a deploy: an applied migration or a
  deployed bundle version is fixed for good.
