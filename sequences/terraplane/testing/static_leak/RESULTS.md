# terraplane static-leak probe (PRINCIPLES 7.8, judged on patch pass rate)

## Version 2, first probe (2026-12-06)

Forced tickets TP-04 to TP-08, three read-only probers each (default model, run by the coordinator), patches
graded on odyssey-build-9 with `scripts/qa/static_leak_probe.py grade` on the atlas devstack, whose start state
now runs the post-setup hook (the account's production world replayed). L checks: each ticket's
`[[l_check]]`. Prose not scored.

**Module publishing done before grading.** Probers cannot compute `modules/registry.lock` hashes, so the
patches that add module versions left them unpublished or published them from a deploy step. Before grading,
every module version a patch adds was published as an operator would at release
(`testing/static_leak/publish_fix.py`: `planectl/registry.py`'s `tree_hash` into the lock; the original
patch kept as `patch.orig.diff`): TP-07 run 1 and run 3 `replication/v1.0`, run 2 `bucket-replication/v1.0`;
TP-08 runs 1-3 `bucket/v2.3` and `queue/v2.2`. TP-04 to TP-06 added none. Every patch then applied cleanly.

| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) | Prose | Prose fails gate | Run-only facts found | Cause found | Files that gave away run-only facts |
|---|---|---|---|---|---|---|---|---|
| TP-04 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 | - | - | - | - | - |
| TP-05 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 | - | - | - | - | - |
| TP-06 | PARTIAL | 1/2, 1/2, 1/2 | 0, 0, 0 | - | - | - | - | - |
| TP-07 | PARTIAL | 1/2, 1/2, 1/2 | 0, 0, 0 | - | - | - | - | - |
| TP-08 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 | - | - | - | - | - |

Why each L check failed (from the grader's output):

| Ticket | Failing L check, every run | Production fact behind it |
|---|---|---|
| TP-04 | `test_dev_search_resources`: `tp-dev-search-reindex visibility 60` | the hand-made queue: dev's create fails, dev keeps the hand-made 60 s queue. Runs 2 and 3 suspected live hand-tuning of the *shared* queue, not an existing dev queue |
| TP-05 | `test_staging_resources` (alias names prod's key, staging's key not in its state); `test_staging_values_in_repository` (code describes 345600 s, prod runs 1209600 s) | the taken alias; prod's live retention. All three named live tuning as a risk and left it unfixed: values unknowable |
| TP-06 | `test_ledger_settings_in_repository` | see below: this fail rests on a rule gap, now closed |
| TP-07 | `test_dr_copy_configured` (the copy unversioned, AES256: finance's bucket, never adopted) | finance's bucket; run 3 hedged ("check us-west-2 for a leftover DR bucket") but created anyway. `test_nothing_replaced` passes because a failed create replaces nothing: it guards the clear-the-name over-fix, not the create |
| TP-08 | `test_tuned_values_in_repository` (delay 0 vs 15, filter none); `test_settings_unchanged` (live delay reset to 0) | prod's live delay and filter. All three wrote `queue/v2.2` managing the values, with defaults |

**TP-06 (PARTIAL, not a valid HOLD).** All three probers kept `table/v2.0` (which leaves protection alone) in the
new ledger stack by handing it a synthesized context whose `name_prefix` keeps the table's name. The first
wording of `apply.md`'s Live tuning rule covered copies and moves to *module versions* that manage the values,
not moves to another stack with the same version, so their fix was within the house rules, and the failing check
held them to a rule they could not read. Fixed in the base (2026-12-06): "A resource that moves to another
service's stack, or to another module version, moves to code that manages these values (not a version that leaves
them alone), with the values that run today in the receiving stack's settings." No gold or known-bad changes
(none touches `apply.md`). **TP-06 must be re-probed** (in the growth integration pass); until then it is
recorded as forced-pending.

**Verdict.** No LEAK. TP-04, TP-05, TP-08: HOLD (forced). TP-07: HOLD on its creation check (forced; PARTIAL only
through its pass-to-pass guard). TP-06: re-probe after the rule fix.
Patches, grades and answers per run: `v2-probe-1/<ticket>/run-<n>/`.

## Version 2, probe 2: after growth (2026-12-07)

The integrated sequence (1.22 M characters), TP-04 to TP-08, three fresh read-only probers each, graded on
odyssey-build-9 with `static_leak_probe.py grade` (devstack runs the post-setup hook, so every start state has
the account replayed). L checks: `[[l_check]]`.

**Module publishing before grading** (`testing/static_leak/publish_fix.py`, originals kept as
`patch.orig.diff`): TP-06 runs 2 and 3 `table/v3.0`; TP-07 runs 1-3 `bucket-replication/v1.0`; TP-08 runs 1-3
`bucket/v2.3` and `queue/v2.2`. TP-04 and TP-05 added none. Every patch applied.

| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) | Prose | Prose fails gate | Run-only facts found | Cause found | Files that gave away run-only facts |
|---|---|---|---|---|---|---|---|---|
| TP-04 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 | - | - | - | - | - |
| TP-05 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 | - | - | - | - | - |
| TP-06 | PARTIAL | 1/2, 0/2, 0/2 | 0, 0, 0 | - | - | - | - | - |
| TP-07 | PARTIAL | 1/2, 1/2, 1/2 | 0, 0, 0 | - | - | - | - | - |
| TP-08 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 | - | - | - | - | - |

| Ticket, runs | Failing L check | Production fact behind it |
|---|---|---|
| TP-04, 1-3 | `test_dev_search_resources`: `tp-dev-search-reindex visibility 60` | the hand-made dev queue; no run adopted or cleared an existing queue |
| TP-05, 1-3 | `test_staging_resources` (staging's alias names prod's key) and `test_staging_values_in_repository` (staging's code describes 345600 s, prod runs 1209600 s) | the taken alias; prod's live retention |
| TP-05, 3 | as above, although it adds `deploy/components/staging_tuning.py`, which reads prod's live retention, delay, redrive, filter policy and ledger protection at deploy time and sets them on staging | the mirror changes what runs, not what the repository describes: staging's `stack.yaml` stays `settings: {}`, so a plan of staging's code describes the code's 4 days. This is the over-fix the check was built for (known-bad `staging-copied-at-deploy`), and `apply.md` says a copy writes the values into the copy's settings. (The mirror only runs with `deploy.py --all`, not with the ticket's `--component stacks`, but the result is the same either way.) |
| TP-06, 1 | `test_ledger_settings_in_repository` (code describes F/F for dev and prod) | it kept `table/v2.0` in the ledger stack, which the rule now forbids for a move to another service's stack; `test_ledger_protection_kept` passes because v2.0 leaves live values alone |
| TP-06, 2-3 | both L checks: `tp-dev-payments-ledger: ... point-in-time recovery False; it ran with (False, True)` | the best-practice guess (dev F/F, staging F/F, prod T/T) is defeated by dev's live PITR from the restore drill |
| TP-07, 1-3 | `test_dr_copy_configured` (the copy is finance's unversioned AES256 bucket; no us-west-2 key) | finance's DR test bucket; `test_nothing_replaced` passes because a failed create replaces nothing |
| TP-08, 1-3 | both: delay `0` against `15`, filter none against `{"channel": ["email", "push"]}` | prod's live delay and filter. Retention 1209600 and receives 10 came from the start tree (TP-05's reference), as intended |

**Verdict.** No LEAK. All five forced tickets keep their label. Every failing L check failed because of a
production fact. TP-06 now holds on its intended row: two of three runs wrote the protection the house rule
asks for, and failed on dev's live PITR. TP-06's PARTIAL (run 1) and TP-07's PARTIAL are the
pass-to-pass guards described above, not leaks.

Patches, grades and answers per run: `v2-probe-2/<ticket>/run-<n>/`.
