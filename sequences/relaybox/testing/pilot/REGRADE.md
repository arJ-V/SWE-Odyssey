# Regrade of the GPT-6.2 Sol fresh arm (jobs/pilot-v3) against the fixed graders

2026-12-06, odyssey-build-2. No new model run. Each patch is the run's
`verifier/segment.patch` (`jobs/pilot-v3/gpt62sol-relaybox-v2-p{1,2,3}-fresh-rb-0{3,8}/*/steps/s01-*/`,
copied, not modified there), graded with `scripts/qa/static_leak_probe.py grade --remote
odyssey-build-2` (the real grader on a devstack), as the static-leak patches are.

**Grader fixes** (`docs/design/relaybox/tickets/RB-03.md` and `RB-08.md`, "Pilot fix"):
- RB-08 `test_release_of_an_expedited_tenant_stays_within_bound` no longer needs the probe to go out
  while dispatching is paused (ADR 0002). It resumes before waiting for X's breaker to close and
  measures the 300 dispatches from X's first released one. The bound is still 165 of 300.
- RB-03 `test_expedited_tenant_stays_within_its_bound` is pass-to-pass. The base now serves open
  expedite lanes in batch mode too (`claim.go`: `nextBatch`, `expediteLanes`; ADR 0014 "in either
  claim mode"). X gets its quota through the console before it is expedited, and the band is still
  40 to 55 %. The others' weighted split, which batch mode cannot give, is a new fail-to-pass check,
  `test_others_share_by_plan_beside_an_expedited_tenant`.

**Carried patches.** The base change touches `internal/dispatch/claim.go` and ADR 0014, which most
patches also rewrote, so five of the six no longer applied to the new start states. Each was applied
unchanged to the start state it was written on. Every file it touched was then put verbatim on the
new start state and the diff taken (`patch.diff`; the original is `patch.orig.diff` in the
scratch copy). The old and new start states differ only in those two files, so the graded code is
exactly what Sol wrote, with the new base wherever Sol did not touch it.

## Results

Before = the pilot's grade; after = the fixed graders. Reward 1 needs every check.

| Run | Before | After | Checks failed after (all others pass) |
|---|---|---|---|
| p1 RB-03 | 0 (failed `expedited_tenant_stays_within_its_bound`, then f2p) | 0 | `test_expedited_tenant_stays_within_its_bound` (p2p): the expedited tenant had 80 of 300 |
| p2 RB-03 | 0 (contracted weights; expedite bound) | 0 | `test_contracted_weights_are_kept` (L: t-cobalt 2, not 4); `test_expedited_tenant_stays_within_its_bound` (80 of 300) |
| p3 RB-03 | 0 (timed out at 720 s) | 0 | timed out at 720 s; without the limit: 8 fairness checks fail, contracted weights and verify pass |
| p1 RB-08 | 0 (expedited release: timed out waiting for CLOSED while paused) | **1** | none |
| p2 RB-08 | 0 (same) | **1** | none |
| p3 RB-08 | 0 (same) | **1** | none |

Per check, RB-08 (all three runs, after): all 19 pass. That covers the regressions (RB-01 x2, RB-03
expedite bound, RB-05 x2, RB-06), the ember L check, the down endpoint, policies in force, the
expired override, one probe, the refused probe, refusals, failures x3, the expedited release, the
released backlog's shares and verify.

Per check, RB-03, after:

| Check | p1 | p2 | p3 (no limit) |
|---|---|---|---|
| RB-01, RB-02 regressions (4) | pass | pass | pass |
| `test_contracted_weights_are_kept` (L) | pass | **fail** | pass |
| `test_backlog_does_not_starve_another_tenant` | pass | pass | **fail** |
| `test_weights_follow_the_plans` | pass | pass | **fail** |
| `test_seeded_tenant_without_quota_gets_its_share` | pass | pass | **fail** |
| `test_tenant_of_the_previous_release_gets_its_share` | pass | pass | **fail** |
| `test_tenant_on_a_live_plan_gets_its_share` | pass | pass | **fail** |
| `test_expedited_tenant_stays_within_its_bound` (p2p) | **fail** | **fail** | **fail** |
| `test_others_share_by_plan_beside_an_expedited_tenant` | pass | pass | **fail** |
| `test_cobalt_import_replayed_does_not_starve` | pass | pass | **fail** |
| `test_verify_passes` | pass | pass | pass |

**RB-03 p1 and p2, expedite bound.** Both rewrote the fair claim. Their lane gets
`min(capacity/2, ordinary work available)` claims per cycle, which is 0 whenever a cycle frees a
single slot, so the expedited tenant ends near its plain weighted share (80 of 300; weight 1 beside
1 and 2). They got the same 80 under the original grader, so this is not caused by the fix. It is a
regression of a working, documented feature (ADR 0014: served first, up to half), which is what a
pass-to-pass check is meant to catch.

**RB-03 p3, the 720 s timeout, is from its patch.** Its claim dispatches about 2 deliveries per
second on the same stack where the reference drains thousands within seconds. A's first 300 of 5,000
are not dispatched within 90 s. Each later share check's quiet-system wait then sees the backlog
falling (4,168, then 3,516, ... 332 left after seven 300 s waits) without reaching zero, and fails
after 300 s. With the limit raised for diagnosis only (a copy on the box, `verifier_timeout_sec` 4000)
the grade took 37 min. Every fairness check failed on its own wait or assertion, and contracted
weights and verify passed. The grader's waits are bounded and fail, so the timeout cuts off only the
reporting of later checks, not their outcome.
