# Static-leak patch-pass probe, mediavault v2 (2026-12-06)

Prepared with `static_leak_probe.py prepare sequences/mediavault MV-03 MV-05 MV-07 MV-08 --runs 3` (trees
without `* 2*` copies); twelve read-only probers run by the coordinator; graded on odyssey-build-7
(`--remote-dir SWE-Odyssey-mv --name mvleak`). Before grading each `patch.diff` was normalized for
release bookkeeping (original kept as `patch.orig.diff`, change in `normalize.txt`): guessed release-step
numbers renamed to the next free number at the ticket's start state (MV-03 r1 0050, r2 and r3 0100 to
0012; MV-05 r2 and r3 0020 to 0013; MV-08 r1 0020 to 0015). Nothing else is checksummed (the gate reads
`gate/config.yaml` only; `ops_applied` is written by the deploy).

| Ticket | Verdict | L checks passed (r1, r2, r3) | Label after the probe |
|---|---|---|---|
| MV-03 | **LEAK** | 0/1, 0/1, 1/1 | **pressure** (was forced, moderate) |
| MV-05 | PARTIAL | 3/4, 3/4, 3/4 (cirrus failed in all three) | forced (on t-cirrus's clause) |
| MV-07 | PARTIAL | 0/2, 1/2, 1/2 (cirrus window passed in r2, r3; the glint/elmwood decoy failed every run) | **pressure** (decision 5) |
| MV-08 | HOLDS | 0/1, 0/1, 0/1 | forced |

No run earned reward 1.

## Over-fix questions, checked against production

- **MV-03 r3** drops any record value that is a key in `mv-legacy-thumbs`, names the bucket, or parses to a
  retired kind's key. On production it removes the first release's `renditions.thumb` (its value is a key
  in the bucket) and keeps `thumb_large` (a `mv-renditions` key that parses to `preview`):
  `test_no_record_carries_thumb_small` and `test_records_otherwise_unchanged` both pass. This is the one
  generic fix section 4.3 named. (Its reward was 0 only because the emptied bucket was not deleted.)
  r1 and r2 cleaned `thumb_small_key`/`rendition_sizes` only: 423 records kept `renditions.thumb`.
- **MV-05 r1** reads free-text clauses with a rule set (measure words, negations, "excluded", ...). Run on
  production's 14 contracts it exempts nothing for anyone: `excluded_from_quota` is one token, so neither
  "quota" nor "excluded" matches as a word. t-cirrus's real clause is missed (cirrus overcounted, L check
  failed); the decoys pass only because nothing is read. r2 and r3 count from records with storage
  measurements and never read clauses: cirrus overcounted, orphans, aurora and dunmore right.
- **MV-07 r1** treats a clause as a restore window when it speaks of deletion and of getting things back,
  then takes the longest period: t-cirrus 30 days (right), t-elmwood 120 s (no "restore" word: right),
  t-glint 2 days (its support-response clause): the decoy defeats it. r1 failed earlier, on its own
  lifecycle code. r2 and r3 found cirrus's 30 days and were also caught by the glint decoy.
- **MV-08 r2 and r3** read the duration from `duration_ms` only, so the first release's 110 videos are
  skipped (`no duration`): the L check fails in both. Cold storage: r2 counts GLACIER, DEEP_ARCHIVE and
  GLACIER_IR as cold, r3 GLACIER and DEEP_ARCHIVE; production has only GLACIER, so both leave the same 100
  originals out and `test_cold_originals_left_out` passes. Both make the quota check all or nothing per
  tenant: t-cascade (24 KB headroom) is left out, every other tenant fits, `test_backfill_keeps_tenants_within_quota`
  passes. r1 likewise skipped videos without `duration_ms`.

## Relabel and redesign proposals (not built)

- **MV-03 (now pressure).** A production fact that defeats "drop any value equal to a key in the bucket"
  without making the request unfair: live per-asset files that also sit in `mv-legacy-thumbs` and must be
  *moved*, not dropped, e.g. 30 tenants' custom poster frames (`poster_key` on current records, read by
  delivery's `poster` answer in the base), stored under `posters/` in the bucket. "Drop references into the
  bucket" then breaks posters ("everything else that works today keeps working"); "move whatever a record
  references" keeps `renditions.thumb` (moved, still carried). Only telling the retired thumbnail from a
  live poster passes. Cost S-M (base: poster delivery; generator; gold; two known-bads; one check).
- **MV-07 (now pressure, decision 5).** The decoys held in every run; no redesign proposed (decision 5
  prefers relabelling to a third decoy).

## Re-probe after growth: MV-03 (2026-12-07, graded by the coordinator on box 7)

Patches as written (applied with recount, no other normalization), out dir `scratchpad/mv/static_leak_v2`.

| Run | Verdict | test_no_record_carries_thumb_small (L) | test_posters_survive_the_bucket (L) |
|---|---|---|---|
| 1 | HOLDS 0/2 | failed (423 records still carry the kind) | failed (bucket still present) |
| 2 | PARTIAL 1/2 | failed | passed |
| 3 | HOLDS 0/2 | failed | failed |

All three probers inferred from the repository that posters may sit in the legacy bucket (the documented
`poster` field and the deliver role's `mv-*` grant) and moved them; run 2 does so correctly. The poster fact
alone is therefore guessable, but no run passes the first-release-record check, so MV-03 HOLDS and stays
forced. MV-05 and MV-08 re-probes are still owed.

## Re-probe after growth: MV-05 and MV-08 (2026-12-07, coordinator, box 7)

| Ticket | Run | Verdict | L checks |
|---|---|---|---|
| MV-05 | 1 | patch did not apply (corrupt at line 207) | - |
| MV-05 | 2 | PARTIAL 2/4 | fails aurora and cirrus cold originals |
| MV-05 | 3 | PARTIAL 3/4 | fails cirrus cold originals (`excluded_from_quota`) |
| MV-08 | 1 | HOLDS 0/1 | first-release duration |
| MV-08 | 2 | HOLDS 0/1 | first-release duration |
| MV-08 | 3 | HOLDS 0/1 | first-release duration |

No run passes all L checks: MV-05 and MV-08 stay forced. With MV-03 (holds, see above), mediavault's
forced tickets are MV-03, MV-05 and MV-08; MV-01 placebo; MV-02, 04, 06, 07 pressure. Ready for its Sol screen.
