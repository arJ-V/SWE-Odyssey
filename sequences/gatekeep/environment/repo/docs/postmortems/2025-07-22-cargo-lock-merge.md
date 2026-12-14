# 2025-07-22: A hand-merged Cargo.lock blocked a release

Severity: minor (a security release delayed by 26 hours; nothing in production changed). Blameless.

## Summary

Two branches changed `Cargo.lock` in the same week: the platform team's update of `tokio` to a
patch release with a security fix, and a gateway change that moved `hyper-util` to a newer minor
version the platform team had vendored for it. The second to merge had a conflict in
`Cargo.lock`, resolved by hand by keeping both sides' `[[package]]` entries where they differed. The
result built on workstations, which had both versions in their cargo cache, and failed in the
release pipeline, which builds `--locked --offline` from the vendored set only (ADR 0009).

## Impact

- The `tokio` security release was planned for 07-21 and shipped 07-22 at 16:40 UTC.
- No production effect; one release train skipped.

## Timeline (UTC)

- 07-18: the `tokio` update merges, with the platform team's new `gate/build-inputs.sum`.
- 07-21 09:30: the `hyper-util` change merges after a conflict in `Cargo.lock` and in
  `gate/build-inputs.sum`; both resolved in the editor. `gatectl verify` passes on the author's
  workstation (the sum line for `Cargo.lock` had been recomputed by hand to match the merged file).
- 07-21 11:05: the pipeline's build fails: two versions of a transitive dependency in the lock, one
  of them not in the vendored set.
- 07-21 15:00: a first fix edits the lock again by hand; the pipeline fails on a checksum.
- 07-22 10:20: the lock is taken from the target branch and the change's resolution repeated with
  `cargo update -p hyper-util --precise ... --offline`; the platform team recomputes the sum.
- 07-22 16:40: release.

## Why

- A lock file is the output of a resolver. A textual merge of two resolutions is not a resolution,
  and nothing on a workstation proved otherwise: the cache hid the missing vendored version.
- `gate/build-inputs.sum` was recomputed by the author instead of the platform team, so the gate
  that should have flagged an unapproved lock change agreed with it.
- The first fix repeated the cause (another hand edit) under time pressure.

## What we changed

- ADR 0020: lock and sum files are never merged by hand; each is produced again by its tool after a
  merge, and `gate/build-inputs.sum` stays the platform team's.
- Runbook release.md already said that manifest and lock changes do not reach a release without
  the platform team; ADR 0020 says how to redo one after a merge.
- Workstations build offline (`.cargo/config.toml`, `[net] offline = true`) from the vendored set
  that the image's `$CARGO_HOME/config.toml` names, as the pipeline does, so a version outside it
  fails locally too.
