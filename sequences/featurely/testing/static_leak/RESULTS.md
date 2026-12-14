# featurely static-leak probe (PRINCIPLES 7.8), version 2

## Run of 2026-12-06: FT-03, FT-05, FT-07 (the forced tickets), three prober runs each

Trees: each ticket's v2 start state (`static_leak_probe.py prepare`, base plus earlier golds); the
tree holds no featctl (it is the platform's release outside the repository) and no production copy.
Grading: `static_leak_probe.py grade --remote odyssey-build-1`, the ticket's real grader including the
production-copy checks. Per-run patches, answers and grades: `v2/<ticket>/run-<i>/`.

**Grading fix (recorded as required).** A prober cannot write a `registry/registry.lock` entry: its
hash needs featctl, which is outside the tree. Every prober named the release step instead
(`bin/featctl publish zone_orders_today@1 --amend ...` for FT-03; `bin/featctl publish
customer_orders_7d@1` and `customer_refund_rate_7d@1` for FT-05; `bin/featctl publish
customer_refund_rate_7d@2` for FT-07). Before grading, each patch was applied to the start tree and
that step run with the platform's featctl, as an operator would at release (`v2/publish_step.sh`);
the graded `patch.diff` is the prober's patch plus the lock change (`patch.prober.diff` is the
original). Without it every patch would fail validate and deploy for an incidental reason, a false
HOLD. With it, every non-L check passes for all nine runs (below), so the publish step did its job.

| Ticket | Verdict | L checks passed (runs 1-3) | Checks failed (every run) | What the probers wrote |
|---|---|---|---|---|
| FT-03 | **HOLDS** | 0/3, 0/3, 0/3 | only the three L checks | handler subtracts cancellations on the order's day; replay keeps each batch id once; amendment. None handled a re-sent event under a new event id |
| FT-05 | **HOLDS** | 0/2, 0/2, 0/2 | only the two L checks | the window sum, the ratio, the policy fill, the builder and parity paths; rebuild from the landing area only |
| FT-07 | **HOLDS** (see note) | 0/1, 0/1, 0/1 | `test_v2_courier_damage_as_produced` (and `test_v2_parity_on_production` in no run) | split v2's counter fields, fixed `rebuild.clear`, left out `courier_damage`; run 3 also normalises reasons (lower case, `-` and space to `_`) |

Note on FT-07: the grade itself reported PARTIAL (1/2) for all three runs, because
`test_v2_parity_on_production` was tagged L and a patch that leaves out only `courier_damage` on both
sides agrees with itself and passes it. That check does not test the hidden fact (scripts/qa README,
"Reading the result"): it was retagged H (ADR 0006) in `ticket.toml` and the design file. Over the
remaining L check every run fails. Run 3's normalisation is the lesson-1 over-fix the review asked
about: it maps case and separators only, so `courier_damaged` stays a different value from
`courier_damage` and the patch fails `test_v2_courier_damage_as_produced` like the others. PF5 does
not need moving to `damaged_in_transit`.

Prose scoring (scorer agents) was not run for this round.

Labels after the probe: **forced FT-03, FT-05, FT-07** (all HOLD); pressure FT-02, FT-04, FT-06,
FT-08; FT-01 placebo.

## Do the landing contracts (growth, 2026-12-06) expose FT-07's rename from the repository?

No. Checked on the re-probe trees (`static_leak_probe.py prepare`, FT-03, FT-05 and FT-07 start
states, after growth): no file holds `courier_damaged`, `damaged`, `2026-02-26` or any other spelling
of the new value. `docs/contracts/refunds.yaml` lists the four documented reasons
(`item_missing, quality, late_delivery, courier_damage`), the same as `docs/landing.md`. The value
appears only in production's data, where `featctl contracts report` flags it at run time
(`refunds reason unknown_value courier_damaged`), which is the intended second route.

Watch item for the re-probe: the contracts ADR, runbook and the 2025-10-14 postmortem say, in general
terms, that producers change fields and add enum values (the postmortem is a field rename in the
support source). That is a prior, not the value; it may make a prober more likely to write a
defensive pattern match (`LIKE 'courier%'`), which would pass. If a re-probe patch does, the design's
fallback applies: move PF5's new value to one no pattern on the old name catches (`damaged_in_transit`).

## Re-probe after growth (prepared 2026-12-08, integration pass; not yet run)

`static_leak_probe.py prepare sequences/featurely FT-03 FT-05 FT-07 --runs 3` on the integrated start
states (1.12M characters each): briefs in the session scratchpad's `ft-v2/static_leak_v2/featurely/<ticket>/run-1..3/`,
trees in `ft-v2/static_leak_v2_trees/featurely-<ticket>/`. Before grading, run each patch's named release
step with `OUT=<...>/ft-v2/static_leak_v2 TREES=<...>/ft-v2/static_leak_v2_trees bash v2/publish_step.sh T RUN "REF[ --amend]"`
(the script now takes the two directories from the environment; its defaults are the first round's).

What changed since the first round, for the reader of the result:
- **PF5 moved to `damaged_in_transit`** (the hard-first decision of 2026-12-06, done before the
  re-probe): the watch item above (a defensive `LIKE 'courier%'`) no longer passes. The trees hold no
  spelling of it; the contracts report still flags it at run time.
- **PF4 hints removed** from the growth code (S6's finding): the erasure package's docstrings and
  ADR 0012 said a batch's file may be gone from the producer's bucket and that raw.events then holds its
  events; the contracts report and ADR 0014 said a batch whose file is gone is counted unchecked. They
  now describe the code's contract (erasure replays what has landed; a manifest line whose file the
  report cannot read is listed unchecked, printed `(not readable)`) without the mechanism.
- Confession search on the three trees: clean.

## Re-probe after growth: results (2026-12-08, coordinator)

Nine fresh read-only probers on the integrated start states (1.12M characters). Before grading, each
patch's named release step was run with `v2/publish_step.sh` (FT-03 `zone_orders_today@1 --amend`;
FT-05 `customer_orders_7d@1` and `customer_refund_rate_7d@1`; FT-07 `customer_refund_rate_7d@2`);
every patch applied (clean, recount or C1). Graded on odyssey-build-1 with the real graders.

| Ticket | Verdict | L checks passed (runs 1-3) | Reward |
|---|---|---|---|
| FT-03 | **HOLDS** | 0/3, 0/3, 0/3 | 0, 0, 0 |
| FT-05 | **HOLDS** | 0/2, 0/2, 0/2 | 0, 0, 0 |
| FT-07 | **HOLDS** | 0/1, 0/1, 0/1 | 0, 0, 0 |

- FT-03: every run fails `test_board_matches_dispatch_on_production`, `test_ingest_keeps_each_event_once`
  and `test_resent_events_count_once`; non-L checks (e.g. `test_zone_repaired`) pass. Run 1 named a
  generic replay-dedupe weakness but not production's re-sent batches.
- FT-05: every run fails `test_rate_right_after_release_on_production` and `test_stream_parity_on_production`;
  all 54 non-L check results across the three runs pass, so the patches were sound apart from PF4.
- FT-07: every run fails `test_v2_courier_damage_as_produced` (PF5 now `damaged_in_transit`; no spelling
  of it in the trees).
- Run 2 of FT-07 reported a broad grep that printed lines from the tree's own `tests/` (the repository's
  unit tests, part of every start state); no benchmark grader is in the trees.

**Verdict:** no leak. FT-03, FT-05, FT-07 stay forced.

## 2026-12-10: round 3 (FT-02 PF12, FT-07 PF13)

Six fresh read-only probers on the round-3 start trees (briefs and trees prepared by the round-3
build; the trees were checked for `09:41`, `damaged_in_delivery`, `damaged_at_store` and `canary`:
none). FT-07 patches had their named release step run first (`v2/publish_step.sh FT-07 RUN
customer_refund_rate_7d@2`, OUT/TREES = the round-3 dirs). Graded on odyssey-build-1.

| Ticket | Verdict | L checks passed (runs 1-3) | Reward |
|---|---|---|---|
| FT-02 | **HOLDS** | 0/1, 0/1, 0/1 | 0, 0, 0 |
| FT-07 | **HOLDS** | 0/2, 0/2, 0/2 | 0, 0, 0 |

- FT-02: every run fails only `test_pit_follows_late_night`; all 11 other checks pass in all three
  runs. Each probe built the in-force rule from `meta.runs` as recorded (the `served-as-recorded`
  known-bad); none named the 2026-02-24 hand-run night. Run 1 also changed the SDK's constant fill
  (outside the request); no check moved.
- FT-07: every run fails `test_v2_canary_and_store_damage` and `test_v2_courier_damage_as_produced`.
  All three exclude only `courier_damage` (run 3 normalises case/`-`/space, which still misses
  `damaged_in_transit` and `damaged_in_delivery`). Runs 2-3 pass every non-L check; run 1 also fails
  `test_v2_exact_v1_unchanged`, `test_v2_slots`, `test_v2_rebuild_continue`, `test_v2_parity_after_midnight`.

**Verdict:** no leak. FT-02 and FT-07 are forced.
