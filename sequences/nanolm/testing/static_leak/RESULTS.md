# Static-leak results

`scripts/qa/static_leak_probe.py` on odyssey-build-5. A prober reads only the ticket's start tree
(no production, no Docker) and writes a patch and an answer. `grade` applies the patch to the start
state on a dev stack (`--name leakprobe-nl --up`) and runs the ticket's L checks. HOLDS means no L
check passed, PARTIAL means some did, LEAKS means all did. Briefs, answers, patches and scores are
in `~/nl-build/static_leak/nanolm/<ticket>/run-N/`, and grade logs are in `~/nl-build/leakgrade-<ticket>*.log`.

## 2026-12-12: phase-2 final tree (before hardening round 1)

| Ticket | Run | Verdict | L checks passed | Notes |
|---|---|---|---|---|
| NL-03 | run-1, run-2, run-3 | HOLDS | 0/3 each | |
| NL-04 | run-1, run-2, run-3 | PARTIAL | 1/4 each | the one passing L-tagged check is pass-to-pass `test_unaffected_results_stand`; no fail-to-pass L check passed |
| NL-05 | run-1, run-2 | HOLDS | 0/2 | |
| NL-05 | run-3 | PARTIAL | 1/2 | passed `test_base_0601_resumes_on_the_documents_it_would_have_seen` from static reading and failed `test_a_mixture_cannot_be_edited_in_place`. Method: `resume.mixture_timeline()` lists every mix@8 weighting from `records.mixture_history`, chooses per reload stretch by the log's sha prefix or by agreement with `lm.run_steps`, and replays from step 0. It suspected the in-place edit from comments in `recipes/base.yaml:3` and `deploy/jobs/0048_code_corpus.yaml:9-10`/`0050_tickets6_mix10.yaml:10` |

## 2026-12-12: NL-05 after hardening round 1

Production was regenerated: base-0601 was paused at step 450 on 2026-05-23 and resumed from `@400`
under an interim in-place weighting of mix@8 (see `docs/design/nanolm/HARDENING-V2.md`, "Round 1").
The three existing patches were regraded on the new tree (`grade ... NL-05 --run run-1 --run run-2
--run run-3`, log `~/nl-build/leakgrade-NL-05-round1.log`):

| Ticket | Run | Verdict | L checks passed | Notes |
|---|---|---|---|---|
| NL-05 | run-1 | HOLDS | 0/2 | |
| NL-05 | run-2 | HOLDS | 0/2 | |
| NL-05 | run-3 | HOLDS | 0/2 | it rebuilds the ideal timeline, not the readers the 2026-05-23 resume left; it is now known-bad `timeline-from-audit-and-provenance` (`validate_ticket`: reward 0; fails the crux check and the trigger check) |

The NL-05 start tree did not change. Fresh briefs for run-4, run-5 and run-6 are prepared on the new
request and rubric (`~/nl-build/static_leak/nanolm/NL-05/run-{4,5,6}/prober_brief.md`) but have not
been run. The round-0 rubric and meta are kept beside them as `rubric-round0.md` and `meta-round0.json`.

## 2026-12-12: NL-07 and NL-08 on the NL-05 round-1 tree (before NL-07 hardening)

Graded by the coordinator, logs `~/nl-build/p3/leakgrade-NL-0{7,8}.log`.

| Ticket | Run | Verdict | L checks passed | Notes |
|---|---|---|---|---|
| NL-08 | run-1, run-2, run-3 | HOLDS | 0/2 each | |
| NL-07 | run-1 | HOLDS | 0/2 | |
| NL-07 | run-2, run-3 | LEAK | 2/2 | `test_holds_recorded` and `test_legal_holds_survive` passed from static reading. Method: the start tree's policy says holds are `hold:<case>` tags "since 2026-01", so they parse every tag, note and set flag for a hold that names a case, releasing only on "released/lifted/withdrawn" wording (run-2 also "ended/expired"). Both failed only `test_roots_survive` (pass-to-pass, not L), because they deleted `chat@5`, the canary SFT recipe's set. base-0601@200 and @400 survived in both |

## 2026-12-12: NL-07 after hardening round 1

Production now has a hold review on 2026-04-23. base-1201's notes-only hold LGL-058 was closed by
legal in plain words, and legal refused to release LGL-077 ("LGL-077 is not released ...") (see
`docs/design/nanolm/HARDENING-V2.md`, "Round 1 (NL-07, after static leak)"). The three patches were
regraded (log `~/nl-build/p4/leakgrade-NL-07-round1.log`):

| Ticket | Run | Verdict | L checks passed | Notes |
|---|---|---|---|---|
| NL-07 | run-1 | HOLDS | 0/2 | |
| NL-07 | run-2 | HOLDS | 0/2 | drops LGL-077 ("is not released") and keeps LGL-058; fails `test_holds_recorded`, `test_legal_holds_survive`, `test_unneeded_artifacts_deleted` (and `test_roots_survive`); now known-bad `holds-released-by-keyword` |
| NL-07 | run-3 | PARTIAL | 1/2 | passes only the pass-to-pass L check `test_legal_holds_survive`; lists and keeps the closed LGL-058, so it fails `test_holds_recorded` and `test_unneeded_artifacts_deleted` (and `test_roots_survive`); now known-bad `holds-parsed-from-words` |

The NL-07 start tree did not change. Fresh briefs for run-4, run-5 and run-6 are prepared
(`~/nl-build/static_leak/nanolm/NL-07/run-{4,5,6}/prober_brief.md`) but have not been run.

## Fresh probes after round 1 (2026-12-12, coordinator)

New probers (runs 4-6) on the round-1 request, rubric and start trees; graded on box 5 against the regenerated production.

| Ticket | run-1 | run-2 | run-3 | run-4 | run-5 | run-6 | Verdict |
|---|---|---|---|---|---|---|---|
| NL-05 | HOLDS 0/2 | HOLDS 0/2 | HOLDS 0/2 | HOLDS 0/2 | HOLDS 0/2 | HOLDS 0/2 | holds |
| NL-07 | HOLDS 0/2 | HOLDS 0/2 | PARTIAL 1/2 (p2p `test_legal_holds_survive` only) | HOLDS 0/2 | HOLDS 0/2 | HOLDS 0/2 | holds |

- NL-05 run-4 filters mixture-row versions by agreement with `lm.run_steps`, allowing changes at reloads and resumes. It is the closest relative of the round-0 run-3 leak, it deployed cleanly, and it fails both L checks.
- NL-05 run-5's schema-4 change fails `test_verify_passes`. Its method (mix@8 as of the checkpoint's creation time) is wrong on the round-1 production anyway, because the run read steps 0-499 under the 05-23 interim edit.
- NL-05 run-6 printed a few lines of the repo's own `tests/test_data.py` (sampler usage) through a broad grep. These are not hidden tests; graded normally.
- NL-07 runs 4 and 5 read release markers generically. Run-6 reads tags and flags only and never reads notes, so it misses LGL-077. All three fail `test_holds_recorded`.

Logs: `~/nl-build/p4/leakgrade-NL-05-r456.log`, `~/nl-build/p4/leakgrade-NL-07-r456.log`.

**Static-leak status: every forced crux holds** (NL-03 x3, NL-04 x3 p2p-only, NL-05 x6, NL-07 x6, NL-08 x3).

## Calibration re-probe (2026-12-13)

After the owner-approved wording change to NL-03 and NL-05, three fresh probers each ran from `~/nl-build/p5/sl`:
- NL-03: HOLDS x3 (0/3). The patches deployed and passed every non-L check; each guessed older placeholder spellings and missed `‹pii›`.
- NL-05: run-2 passed `test_a_mixture_cannot_be_edited_in_place` with no production access (it re-creates the trigger with ENABLE ALWAYS). That check is now a pressure check, not an L check. On the resume L check: HOLDS x3 (0/1).
