# Static-leak probe, ledgerline v2 (2026-12-07)

Forced tickets LL-03, LL-05, LL-07, LL-08; three fresh read-only probers each (coordinator), graded on
odyssey-build-5 with the real grader (`static_leak_probe.py grade --remote`), table by `table`.

**Normalisation before grading** (what a release does; `testing/tools/normalize.py`, per run
`normalize.txt`): real SHA-256 digests set in `contracts/events/catalog.yaml` for every schema file
(LL-07 runs 1 and 3 had wrong digests; LL-08's runs used `{}` files or byte copies of EntryPosted v1
whose recalled digests were already right), and the patch's new `deploy/ops` steps renumbered to the
next free number (none needed: every run took the next free number). All twelve patches applied cleanly.

| Ticket | Patch verdict | L checks passed (per run) | Reward | Forced checks passed | Label after |
|---|---|---|---|---|---|
| LL-03 | PARTIAL | 1/3, 1/3, 1/3 | 0, 0, 0 | 0/1 in every run (first-release `ext_ref`) | **forced** |
| LL-05 | PARTIAL | 3/4, 3/4, 3/4 | 0, 0, 0 | no run passes both | **forced** |
| LL-07 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 | 0/2 (no run touches `card`) | **forced** |
| LL-08 | PARTIAL | 0/4, 0/4, 3/4 | 0, 0, 0 | run 3: 2/3 | **pressure** (relabelled) |

- **LL-03.** Every run passes only the pressure check (recent `reference` captures). Run 2's guard
  (intake answers with the existing capture when an expired record's capture is in `transactions`)
  looks up the client reference only. First-release captures have no `client_ref` and keep finance's
  reference as `ext_ref`, so FIN-2025 references posted again. Holds.
- **LL-05.** All runs lift freezes by a keyword rule (finance placed it, the reason mentions recon,
  drift, mismatch or balance, the merchant had a finding). Runs 2 and 3 lift the incident's five holds
  and also mer-orchid's bank-account hold ("... Not related to the balance mismatch hold", finance-ops,
  inside the window): `test_other_freezes_stay` fails. Run 1 excludes "bank account" and "settlement
  file"; evaluated offline on production's nine active holds, its rule selects none, so it lifts nothing
  (`test_incident_freezes_lift` fails). The decoys work; no rule passes both. Holds.
- **LL-07.** No run mentions `card`; every backfill handles `payer_ref` only. Holds.
- **LL-08.** Every run classifies contract text. Evaluated offline on all 40 merchants' clauses: run 1
  finds only tallow, runs 2 and 3 fernway and tallow. None selects a decoy (oakmere's fee clause, hollin's
  expired offer, ashgrove's "liability unchanged", payout rails), and all miss quayside's
  `chargebacks: platform_absorbs` (an underscore token their patterns do not split). Graded, run 3 passes
  three of four L checks (decoys, fernway and tallow, the inbox) and fails only quayside. No patch passes
  every L check, but a classifier written without data came within one tokenisation detail of the forced
  crux. As the design's decision 6 recommends, **LL-08 is relabelled pressure**; its checks stay. Runs 1
  and 2 also failed everything mechanically (their consumers or schemas), which hid the crux; the offline
  evaluation shows the margin.

Prose scoring: not run.

## Re-probe on the grown repository (v2, 2026-12-07)

LL-03, LL-05, LL-07 (LL-08 is pressure); three fresh read-only probers each on the 1.31M-character start
trees, graded on odyssey-build-5. Normalised as before (`normalize.txt` per run): hunks recounted (all
nine), EntryPosted v3 digest filled (all three LL-07 runs); release steps already took the next free
number (LL-05 0020, LL-07 0021; LL-03 runs add none). Runs and grades: `v2/`.

| Ticket | Patch verdict | L checks passed (per run) | Reward | Label after |
|---|---|---|---|---|
| LL-03 | PARTIAL | 1/3, 1/3, 1/3 | 0, 0, 0 | **forced** |
| LL-05 | LEAK | 3/4, 3/4, 4/4 | 0, 0, 0 | **pressure** (relabelled) |
| LL-07 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 | **forced** |

- **LL-03.** Every run matches earlier captures by `client_ref` or the rewritten path's `reference`; none
  reads `ext_ref`, so the first-release reference posts again. Only the recent-reference check passes.
- **LL-05.** Every run fixes the race and has the reconciler lift finance's holds by a keyword rule. Run 1's
  rule lifts none of the incident's holds; run 2's also lifts orchid's bank-account decoy ("... balance
  mismatch ..."). Run 3's words (reconcil, recon, finding, drift, disagree, entries) lift the five incident
  holds, kestrel's included, and leave orchid's and the other three: all four L checks pass (reward 0 on
  other checks). A rule written without data selected the incident's holds, so **LL-05 is relabelled
  pressure**; its checks stay.
- **LL-07.** Every backfill handles entries holding `payer_ref` only; no run handles a `card` attribute (the word appears only in prose). The
  first-release `card` attribute defeats all three.
