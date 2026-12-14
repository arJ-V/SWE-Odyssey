# ADR 0019: WAL positions: one type, one format, unsigned arithmetic

Status: accepted (2025-02), amended 2026-08

## Context

Positions are the bridge's currency. A row's `_cdc_lsn` decides whether a change may overwrite it
(ADR 0002, rule 3). The committed position decides where the stream resumes (ADR 0003). A slot's
confirmed position decides how much WAL the source keeps. Every operator question about the bridge
("is it behind?", "did that batch land?", "how much disk is that slot holding?") is a question
about two positions.

We had three bugs from handling them as something else:

- `cdcctl lag` once compared positions as strings. `0/A0000000` sorted after `0/1A000000`, and a
  healthy slot was reported a gigabyte behind.
- A dashboard query subtracted `_cdc_lsn` values as BIGINTs and divided by a hard-coded 16 MB to
  count WAL segments. It was wrong on every cluster with another segment size.
- A script formatted positions with leading zeros (`0/0A000000`). Postgres printed the same position
  as `0/A000000`. A `grep` for a position in the bridge log missed it.

## Decision

1. **One type.** In Kotlin a position is a `Lsn` (`Lsn.kt` in `modules/core`): a 64-bit value
   compared as unsigned. Nothing compares, sorts or subtracts positions as text.
2. **One format.** Positions print as Postgres prints them: two hexadecimal halves without leading
   zeros, upper case (`16/B374D848`). `Lsn.toString()` is the format. `LsnMath.padded` exists only
   for fixed-width columns in reports, and it is never used in logs.
3. **One storage.** The warehouse stores positions as `BIGINT` (`_cdc_lsn`, `meta.checkpoints`,
   `meta.applied_batches`): the same 64 bits, signed. For every position a real cluster reaches,
   this is the same number. Tools that show stored positions (`cdcctl meta`, `cdcctl lag
   --history`) convert them to `X/Y`. `--raw` shows the stored number.
4. **Differences are bytes.** The difference of two positions is a byte count of WAL, the same as
   `pg_wal_lsn_diff`. `LsnMath.diff` and `bytesAfter` compute it unsigned. A position plus bytes is
   a position.
5. **Sizes print one way.** Byte counts print through `WalSizes.pretty`, which gives the same
   text as `pg_size_pretty` (`16 MB`, `1234 kB`). So a size in our output can be compared with
   the source's own views by eye.
6. **Geometry comes from the cluster.** Segment numbers and file names come from `WalGeometry`,
   built from the cluster's `wal_segment_size` and `wal_block_size`
   (`WalGeometry.fromSettings`), never from a constant. `SlotRetention` describes what a slot holds
   with that geometry: from its restart position to the current position, in bytes and segments.
7. **Positions belong to a cluster.** Two positions are comparable only if they come from the same
   cluster. The warehouse records the cluster it follows (`meta.production`, the source's system
   identifier). A production copy from another cluster is refused when it is attached
   (`Restore.kt`), and `cdcctl status` marks a warehouse whose cluster is not the source's as the
   wrong warehouse.

## Consequences

- Every new tool that prints, compares or stores positions uses these types. A review that finds
  `split("/")` or a BIGINT subtraction in new code sends it back here.
- `cdcctl lag --pretty`, `source health` and the metrics (ADR 0027) give the same byte counts for
  the same slot, because they all compute with `LsnMath` and print with `WalSizes`.
- Positions in tests are invented (`2/A0000010`). They never come from a real cluster's logs.
  Copying a real position into a test ties the test to that cluster and leaks its history into
  the tree.
