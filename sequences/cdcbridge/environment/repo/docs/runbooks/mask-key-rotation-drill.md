# Runbook: the mask key rotation drill

We rotate the mask key rarely. The last rotation was in 2025-07, with release 3.9.0. Every
rotation so far has found something the previous one did not need, so twice a year we rehearse a
rotation end to end, without rotating anything. `mask-keys.md` says how a real rotation is done.
This runbook sets the rules for the drill, and lists what the drill must show before we would
trust a real one.

## Why drill

A rotation changes every hashed value in the warehouse at once. Hashes are joined across tables
(ADR 0005: the same value hashes the same everywhere). A rotation that misses one table therefore
does not fail. It quietly breaks every join through that table, and the first sign is a report
that matches fewer rows than last week. A drill finds that in a rehearsal, where it costs a
morning.

## Rules

- **Only in a rehearsal.** The drill runs against a rehearsal clone and its warehouse copy
  (`cdcctl rehearse new keydrill-<yyyymm>`). Production's warehouse is never part of it, and
  neither is the production bridge's environment.
- **Drill keys are drill keys.** The drill's new key is generated for the drill, set only in the
  shell that runs the rehearsal (`CDC_MASK_KEY_V<n>` with the next unused version), and destroyed
  with the rehearsal. It is never written to a file in the tree, a ticket or a chat. Production key
  material never leaves the bridge host's identity (ADR 0005), and a drill does not need it: it
  proves the procedure, not the key.
- **The procedure under test is the real one.** The drill ships the steps `mask-keys.md` lists for
  a real rotation, as ops files numbered with the next free numbers (`cdcctl ops diff`), and
  applies them with `cdcctl --rehearsal keydrill-<yyyymm> deploy --all`. The drill's ops files
  live in the drill's branch only, and the branch is deleted after the review.
- **Every hashed table, from the policy.** The list of tables to resync comes from `tables.yaml`
  (each entry with a `hash` decision), not from memory or from the last rotation's ops files.
  `cdcctl policy lint --offline` is clean before the drill starts.
- **Normalizers do not change.** A rotation changes the key, never a normalizer. A normalizer is
  versioned and never changed once named (ADR 0005). Which normalizer applies to each mask kind is
  read from `meta.mask_settings` in the rehearsal's warehouse copy, and the drill must leave those
  rows as it found them.
- **Retired keys stay.** The old key is marked `retired` in `meta.mask_keys` and stays there.
  Nothing is deleted, so a later investigation can still tell which key produced a stored hash.

## What the drill must show

Compare the rehearsal warehouse before and after the drill's deploy, in the rehearsal (`cdcctl
--rehearsal keydrill-<yyyymm> wh query`):

1. **Every hashed column changed.** For each table and hashed column, no value equal to its old
   hash remains in `raw` (except NULLs). A column that still holds old hashes is a table the
   procedure missed.
2. **Formats hold.** The hash-format dq rules pass (`cdcctl --rehearsal keydrill-<yyyymm> dq
   run`). A rotation that produced the wrong length or case fails here first.
3. **Joins hold.** Each mart that joins on hashes gives the same row counts and match counts
   before and after (the support contact report and the marts built on it, ADR 0024's consumer
   list for `marts.support_contacts`). The values of the hashes change. The number of matches must
   not.
4. **Parity holds.** `cdcctl --rehearsal keydrill-<yyyymm> verify-parity` passes for every hashed
   table. Parity hashes the source's values with the settings in force, so it checks the new key
   and the unchanged settings together (runbook `parity-drift.md`).
5. **Time.** The deploy log's time for the resync steps. This is what a real rotation keeps the
   bridge stopped for (ADR 0010), and the platform lead schedules the real one with it.

## After the drill

- Write up the five results in the drill log, with anything the procedure needed that
  `mask-keys.md` does not say. Change `mask-keys.md` in the same week if it was wrong.
- `cdcctl rehearse drop keydrill-<yyyymm>`. Unset the drill key, and close the shell.
- If a check failed, the next real rotation waits until a drill passes.
