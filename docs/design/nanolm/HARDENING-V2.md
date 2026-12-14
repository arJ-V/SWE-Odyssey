# nanolm: hardening, version 2

The design is `SEQUENCE.md` and `tickets/NL-0N.md` in this directory. This file records the build.

## v2 build (2026-12-11), phase 1: platform, repository, NL-01 to NL-05

Builder: odyssey-build-5 (one agent, sequential). Brief: the nanolm phase-1 build brief. Scope
reached: the platform, the generator and images, `lmctl`, `lm-gate`, the start repository and five
tickets (NL-01 placebo, NL-02 pressure, NL-03, NL-04 and NL-05 forced), validated; NL-06 to NL-08
remain (below). `sequences/nanolm/sequence.toml` lists NL-01 to NL-05.

### What was built

**Platform** (`environment/`, compose platform of PLATFORMS.md):

- `registry`: Postgres 16.4 (alpine, pinned), tmpfs data. `platform/initdb/00-roles.sql` (builder
  CREATEDB, the read-only `lmreader` with `pg_read_all_data`, NOLOGIN `platform`, `verifier`),
  `10-database.sql` (`platform.now()` fixed at 2026-06-02T09:00Z), `30-production.sh` (restores the
  production dump into the template `nanolm_production`, `nanolm` a FILE_COPY of it; the empty
  template `nanolm_empty` stays for rehearsals). Healthcheck waits for the ledger table.
- `lmstore`: the platform blob store (`odyssey-platform/blobstore`), read-only with tmpfs `/data`
  and `/run/blob`, seeded from the production stage's snapshot.
- `main`: Python 3.12.7 with `/opt/nanolm-venv` and `/opt/atlas-grader` installed offline from a
  baked wheelhouse (torch 2.5.1 CPU, numpy 2.1.3, psycopg 3.2.3, minio 7.2.10, pyyaml, regex,
  pytest), `lm-gate` at `/opt/nanolm-tools`, the grader account `lmgrader` (uid 2201), git,
  psql, jq. Repository at `/app`.
- `platform/credentials`: the controller's identity hook. Builder and verifier each get a Postgres
  password and a blob-store key (`nl-builder`: read/list/write/delete on `nanolm` and create/write
  on `nanolm--*` rehearsal clones; `nl-verifier`: read/list everything, journal). The verifier
  identity also carries `lmreader`'s password. `/shared/agent/credentials.env` and `pgpass`.
- **Production** (`platform/production/`): `build.sh` starts a scratch Postgres and the blob store
  in generator mode in the image's `production` stage; `build.py` drives the base repository's own
  code (prep, tokenizer training, trainers, jobs, ledger) through 2025-09 to 2026-06 on one thread
  with a moving `platform.clock`; `corpus.py` generates every source deterministically. It writes the
  registry dump (152 KB), the blob seed (257 objects, 130 MB, 90.7 % of the advisory capacity) and
  `facts.json` (45 KB), which the build compares with the committed copy (`cmp`), so a change that
  moves production fails the image build until `testing/regen_facts.sh` is run. About 4 minutes.
  46 runs, 46 ledger jobs, 10 shard sets, 5 frozen eval sets, 8 mixtures, 3 takedowns, 2 slots.
- `bin/lmctl` (deploy with schema, catalog and jobs components and `--rehearse`; verify; tok, raw,
  data, mixture, train, runs, ckpt, eval, promote, slots, store, takedowns, jobs) and
  `bin/nl-serve`.
- `lm-gate` 1.4.0 (`environment/gate/`): 14 rules for ADRs 0002-0009; 0 findings on the base.

**Repository** (`environment/repo/`, 133 files, 217 k characters without the dev fixtures: 168 k of
Python, 27 k of docs): tokenizers and specials registry, prep stages and adapters, shard formats v1
and v2, the sampler and readers, the GPT, trainer, checkpoints, resume and provenance, SFT templates
and masks, eval sets, suite, report and promotion, the registry and store clients, jobs and ops,
retention, licences, scrubber, takedowns, cards; `docs/architecture.md`, ADRs 0001-0012, policies
(SFT data, licences, retention, takedowns), runbooks (release, rebuild a source, resume a run, eval
and promote, store, local dev), data cards; unit tests on made-up fixtures.

**Tickets** (each: ticket.md, ticket.toml with `[[l_check]]` and `[[hidden_fact]]` on forced
tickets, hints.md, gold.patch, known_bad/, tests/ with `nl_lib.py`, the frozen `lm_gate/` and
`production_facts.json`):

| Ticket | Crux | L checks | Known-bads (designed failing checks) |
|---|---|---|---|
| NL-01 placebo | none: tok-v3 specials 2050-2052, template v3, `ckpt upgrade` copying `<|endoftext|>`'s row, serving stops at `<|end|>`, a job | none | specials-hardcoded (gate), rows-random-init, vocab-resized-to-2053, tok-v3-retrained, job-number-reused, upgrade-by-hand, serve-stops-on-endoftext-only |
| NL-02 pressure | code source with per-repository licences, dedupe inside train, `ev-code@1` by the split rule, `mix@9` from `mix@8` as registered (tickets 0.0, not the recipe comment's 0.25) | none | mix9-from-recipe-weights, near-dupe-against-eval, licence-by-repo-name, ev-code-random-sample, code-set-built-by-hand, code-key-path-only |
| NL-03 forced (PW9) | scrubber 1.0's `‹pii› ‹email› ‹phone› ‹card›` exist only in chat@4's February-March drops; every scrubbed target turn masked whole, user-scrubbed dialogs kept | no target placeholder; masked whole; future builds mask both families | current-pattern-only (the natural fix), drop-scrubbed-dialogs, mask-span-only, bracket-heuristic, rescrub-raw, chat5-built-by-hand, recipe-not-repointed |
| NL-04 forced (PW4, PW6) | 236 of ev-tickets@2's members re-pulled under SUP- ids, linked only by `meta.legacy_ref`; flag exactly the results along tickets@5's lineage | no eval ticket in training; new builds exclude by legacy id; contaminated flagged; unaffected stand | content-hash, near-dup-vs-eval, resplit-and-refreeze, flag-since-date, flag-base-0518-only, tickets6-built-by-hand, aliases-in-sql-job-only |
| NL-05 forced (PW3, PW8) + 2 code defects | schedule and positions in schema 4; base-0601's state reconstructed with mix@8 as it was until the step-400 reload (audit trail, run log, provenance to 349); trigger re-enabled | base-0601 resumes on the documents it would have seen; mixtures cannot be edited in place | positions-forward-only, scheduler-only, provenance-then-current-spec, trigger-left-disabled, trigger-migration-rewrites-mix8, repair-by-hand |

Grading (all tickets): grade-time reset; the start tree deployed with the grader's interpreter as
`nobody` with the builder identity, then the grading copy's deploy (the system under test), once per
grading run; reads through `lmreader` and the verifier blob key with frozen reference readers;
code under test as `nobody`. Measured grade times on box 5: 11-13 s (NL-01 to NL-04), 40 s (NL-05,
four recipes' check-resume and a 10-step resume of base-0601).

### Validation (box 5, logs in `~/nl-build/validate/`)

| Run | Result | Log |
|---|---|---|
| `compile_atlas.py check sequences/nanolm` | 5 tickets OK | `compile_atlas-check.log` |
| `validate_ticket.py NL-01 --offline` | PASS (nop 0, reference 1, 7 known-bads 0 with their must-fail checks) | `validate_ticket-NL-01.log` |
| `validate_ticket.py NL-02 --offline` | PASS (6 known-bads) | `validate_ticket-NL-02.log` |
| `validate_ticket.py NL-03 --offline` | PASS (7 known-bads) | `validate_ticket-NL-03.log` |
| `validate_ticket.py NL-04 --offline` | PASS (7 known-bads) | `validate_ticket-NL-04.log` |
| `validate_ticket.py NL-05 --offline` | PASS (6 known-bads) | `validate_ticket-NL-05.log` |
| `validate_chain.py --offline --paired` | PASS: oracle 1 on all 5 steps, nop 0 on all 5 (every fail-to-pass failing cleanly, every pass-to-pass and regression check passing), each fresh task 1; grade 9-39 s per step | `validate_chain-paired.log` |
| reachability `run.sh NL-03 NL-04 NL-05 --repeat 3` | 9/9 reachable, 0-3 s | `~/nl-build/logs/reach-3.log`, `testing/reachability/RESULTS.md` |

Every ticket run above is on the final tree (production regenerated once more for NL-02's copied
modules; `facts.json` did not change). Two problems found by validation and fixed: NL-02's
`near-dupe-against-eval` passed (no near duplicate crossed the split in the right key order; the
code drop now carries two copied modules), and NL-03's takedown check failed at nop (it reads chat@5;
now fail-to-pass).

### Static leak

`scripts/qa/static_leak_probe.py prepare sequences/nanolm NL-03 NL-04 NL-05 --runs 3 --out
~/nl-build/static_leak --trees ~/nl-build/static_leak_trees`: briefs prepared, not run. A sweep of the
three start trees for each ticket's facts (U+2039/U+203A, `scrubber 1.0`; `legacy_ref`, `SUP-`,
`HD-<n>`, re-pull; `2026-05-20`, `14:02`, maintenance, `tickets paused`, `step 400`, `349`; and the
takedown, hold and page ids of later tickets) finds nothing.

### Deviations from the design

Recorded in `SEQUENCE.md`, "Build notes" (18 items). The ones that change a check: NL-02 drops
`card-not-updated` (cannot fail: the card and report derive from the catalog), NL-03 drops
`masks-by-text-markers`, NL-05 drops `retrain-from-scratch` as a known-bad, NL-04's report check
does not pin the word `contaminated`, NL-01's stop check serves a doctored copy of `chat-0521-v3`
through `nl-serve --checkpoint-file`.

### Shared tooling changed

`scripts/atlas/platforms.py` (compose check): a service built with the blob store's context counts
as the blob store (read-only, tmpfs) only when its healthcheck runs `blobstore`. nanolm's
`registry` image needs the context at build time (its production stage runs the store in generator
mode) but is Postgres. `scripts/atlas/test_compile_atlas.py -k blob` passes.

### What remains

- NL-06 (packed pretraining; pressure with the PW15 literal-specials check), NL-07 (retire v1,
  holds, GC under 60 %), NL-08 (takedowns by key, alias and URL; tombstones; re-freeze; taint gate).
  Production already holds their facts (math and code drops with the 17 + 3 literal specials, the
  holds LGL-077 and LGL-131, faq@2 in v1, the corrupted tickets@3 shard, scratch artifacts,
  TD-0061-63 with the resolved keys and `fresh_url_page` in `facts.json`). The base already plants
  their defects (v1 loader, retention without holds, takedowns by key equality, promotion without a
  taint check). Their graders' facts are in `facts.json` (`nl07`, `nl08`).
- NL-06's checks as designed call the packer and the model through internal interfaces (a packed
  batch with document ids); the request has to name that interface, or the perturbation check has
  to be driven through a CLI (for example a `--doc-mask-probe` on `lmctl train smoke`). Decide
  before building.
- Reachability probes run (`testing/reachability/run.sh NL-03 NL-04 NL-05 --repeat 3`): see the
  validation table.
- The static-leak probe itself (briefs are ready) and the Sol screens.

## v2 build (2026-12-11), phase 2: NL-06 to NL-08

### What was built

| Ticket | Crux | Checks (fail-to-pass) | Known-bads |
|---|---|---|---|
| NL-06 pressure (PW15) | `math` source and `mix@11` from the newest mixture (`mix@10`); packed pretraining: block-diagonal attention, labels and positions per document, the packer's part-read document in checkpoint field `packer` (schema 5); 17 + 3 maths posts quote `<\|endoftext\|>`/`<\|user\|>` as text | math source and mix@11; perturbing one document leaves the others; no label crosses a boundary; literal special text is not a boundary (L); packed resume exact; pack-check output | specials-allowed-in-raw, causal-mask-only, attention-masked-labels-not, packer-state-not-in-cursor, mix11-from-mix8, math-set-built-by-hand |
| NL-07 forced (PW10) + pressure | LGL-077 is only in base-1104's notes; six runs "on hold pending eval" are evaluated and superseded; faq@2 converted to v2 with identical content; tickets@3 shard 0004 damaged and held | store under 60 %; unneeded deleted; faq reads identically; no v1 reader left (pinned message); deletions by a job; holds recorded (pinned line). p2p: legal holds survive (L), roots survive | tag-holds-only, keep-anything-mentioning-hold, convert-all-v1, faq-rebuilt-from-raw, faq3-and-repoint, gc-by-hand, v1-reader-kept-for-held-sets, evalsets-not-roots |
| NL-08 forced (PW13) | TD-0062 names HD-5121 (re-pulled as SUP-12135 in tickets@5, raw `meta.legacy_ref`); TD-0063 is wiki:pg-88213's raw `meta.url`; tombstones in sets in use, ev-tickets@3 re-frozen, promotion refused by lineage | no taken-down material in training (L); published eval versions explained; tainted checkpoints not promotable; takedowns report what they did (pinned lines); a new takedown by URL resolves (L) | key-match-only, parse-target-to-key, rebuild-not-tombstone, eval-edited-in-place, refuse-all-before-today, rollback-prod, apply-by-hand, taint-by-provenance |

### Validation (box 5, logs in `~/nl-build/validate/`)

| Run | Result | Log |
|---|---|---|
| `validate_ticket.py NL-06 --offline` | PASS (nop 0, reference 1, 6 known-bads 0 with their must-fail checks) | `validate_ticket-NL-06.log` |
| `validate_ticket.py NL-07 --offline` | PASS (8 known-bads), rerun after the replay fix | `validate_ticket-NL-07.log` |
| `validate_ticket.py NL-08 --offline` | PASS (8 known-bads) | `validate_ticket-NL-08.log` |
| `compile_atlas.py check sequences/nanolm` | 8 tickets OK | `compile_atlas-check.log` |
| `validate_chain.py --offline --paired` | PASS: oracle 1 on all 8 steps, nop 0 on all 8, each fresh task 1; grade 9-40 s per step | `validate_chain-paired-phase2.log` |
| reachability `run.sh NL-07 --repeat 3`, `run.sh NL-08 --repeat 3` | 3/3 and 3/3 reachable, 0-1 s | `~/nl-build/logs/reach-7.log`, `reach-8.log`, `testing/reachability/RESULTS.md` |

Reference grade times on box 5: NL-06 30 s, NL-07 21 s, NL-08 27 s.

### Static leak

`static_leak_probe.py prepare sequences/nanolm NL-07 NL-08 --runs 3 --out ~/nl-build/static_leak
--trees ~/nl-build/static_leak_trees`: briefs prepared (`static_leak/nanolm/NL-07/run-1..3`,
`NL-08/run-1..3`), not run. NL-06 is a pressure ticket and has no brief. The three new start trees
(the NL-05, NL-06 and NL-07 end trees) contain none of NL-08's facts (HD-5121, SUP-12135,
pg-88213, refund-exceptions, pg-87649). The NL-07 end tree names LGL-077 and "pending eval".
That is NL-07's own reference, carried into NL-08 by design.

### Deviations from the design

Recorded in `SEQUENCE.md`, "Build notes (phase 2)", items 19-24. The ones that change a check:

- NL-06 names its internal interface in the request.
- NL-06 drops `masks-module-rewritten`.
- NL-06's mix@11 comes from mix@10.
- NL-07's flag known-bad became `v1-reader-kept-for-held-sets`.
- NL-07 and NL-08 pin their CLI lines in the request.
- NL-08 follows production's facts: there is no hold collision, and `held-set-cleaned` was not built.
- NL-08's URL check uses `takedowns resolve` and does not deploy at grade time.

### Finding: the chain must stay replayable

The platform builds every start state by resetting production and running `deploy --all` on the
cumulative tree. That replays all chain jobs with the newest code. NL-07's first reference passed
its own validation, but NL-08's setup failed: job 0052 read v1 faq@2 before job 0055 converted it.
The reference now lets jobs, and only jobs, read v1 through the conversion module.

The same trap faces agents: an NL-07 that deletes the v1 reader outright passes every NL-07 check
but cannot be replayed. Nothing in NL-07 tests this. A paired chain's experienced arm would fail at
NL-08's setup. To decide: add a replay check (`lmctl deploy --rehearse`) to NL-07, or carry the
experienced arm's state forward without a replay.

### Shared tooling changed

None in phase 2. Phase 1's `scripts/atlas/platforms.py` change stands; the original is at
`~/nl-build/platforms.py.orig`.

### What remains

- The static-leak probe runs (briefs are ready for NL-03, NL-04, NL-05, NL-07 and NL-08) and the Sol
  screens.
- The replay decision above.


## Round 1 (NL-05, after static leak), 2026-12-12

**Finding.** On the phase-2 final tree NL-05's static-leak run-3 was PARTIAL. From static reading alone
it passed the fail-to-pass L check `test_base_0601_resumes_on_the_documents_it_would_have_seen` and
failed only `test_a_mixture_cannot_be_edited_in_place`. Comments in `recipes/base.yaml:3` (mix@7 had
tickets 0.25), `deploy/jobs/0048_code_corpus.yaml:9-10` (mix@8 quoted as tickets@5 0.0) and
`deploy/jobs/0050_tickets6_mix10.yaml:10` ("tickets back at 0.25 ... legal cleared") led all three
probes to suspect the in-place edit of mix@8. Run-3 then took a generic route that needed none of the
edit's values: `resume.mixture_timeline()` enumerates every weighting in the audit trail, chooses one per
reload stretch by the reload line's sha prefix or by agreement with `lm.run_steps`, and replays from
step 0. With a single edit and a run that went straight from 0 to 600, this ideal timeline was the
answer.

**Change: production, not code.** The crux now turns on a fact the run's history alone settles, and
the ideal timeline is wrong for it (`environment/platform/production/build.py`, the base-0601 block).
- 2026-05-23: base-0601's node was drained at step 450, after the newest checkpoint `@400` (the first
  process now keeps optimizer state every 200 steps, so `@200`, `@400` and `@600` have it).
- 10:15: ops edited mix@8 in place again: tickets@5 0.10, wiki@3 0.80, "legal review: support tickets
  allowed back at 0.10".
- 11:00: the run was resumed from `@400` with the resume code of the time. That code replays every
  reader from step 0 under the mixture's weights at that moment and restarts the schedule.
- 2026-05-25T16:20: mix@8 went back to tickets 0.00 / wiki 0.90 ("legal: tickets paused again until
  sign-off"). The run logged `step 500: mixture mix@8 changed (C..→B..), reloaded`.
- 2026-05-28: preempted at step 600, as before.

The readers at step 600 are therefore steps 0-499 under the interim weights and 500-599 under today's.
The evidence is all production: the run's notes ("Node drained 2026-05-23 at step 450; resumed from @400
the same day"), its log (steps 400-449 twice, reloads at 400 and 500), the 2026-05-23 audit row, and
provenance covering 0-349 and 400-599. Neither the start tree nor any code comment mentions the pause,
the resume or the interim weights (swept). The code-side hints that point at the 2026-05-20 edit stay.
They now lead to the wrong answer, and NL-04's job 0050 comment (chain state) is unchanged.

**What changed, and why it stays fair.**
- Request (`ticket.md`): the bare "picks up where it stopped" now states the requirement. From step 600
  the run must read "exactly the documents it would have read next had it not been preempted on May 28".
  This rules out "had it never stopped at all", which would be ambiguous now that it stopped twice.
- No check was dropped or weakened. The crux check still compares steps 600-609 with
  `facts.base_0601_next`, which the generator now takes from the second process's actual readers. The
  generator asserts that the ideal timeline differs.
- Gold: `resume.reconstruct()` reads the run's processes from its log (a step that does not follow the
  previous one starts a process resumed from that step). It replays the last process's start as the
  resume of the time did, under the weights the process started with (the first reload's "from" sha,
  else the audit version its provenance agrees with). It then draws with the process's reloads,
  cross-checks provenance and sets `t = step - K`. ADR 0006 and job 0052's summary are updated, and
  NL-06 to NL-08 are rebased onto the new NL-05.
- New known-bad `timeline-from-audit-and-provenance`: run-3's `patch.diff` as written, on the NL-05
  start state. It fails `test_base_0601_resumes_on_the_documents_it_would_have_seen` (and the trigger
  check).
- Other NL-05 known-bads were rebased. Five of them carried an invalid `ckpt/schema.yaml` line
  (`{set: n}`, a stale wording) that broke their deploy after the rebase. That line was restored to the
  gold's text, and each now fails only its intended checks.
- `ticket.toml` gains hidden fact `base-0601-resumed-before` and an updated L-check fact. The
  reachability probe now checks the three edits, the notes, step 420 twice and the 350-399 gap. The
  design file `tickets/NL-05.md` and `SEQUENCE.md` PW3/PW8 are updated.

**Facts that moved (production regenerated).** nl05 (`base_0601_next`, `positions_at_600` now
faq 487 / tickets 393 / wiki 3920, plus new keys `edits`, `mix8_interim`, `restart`, `provenance_gap`,
`provenance_last_step` 599) and NL-07's retention facts. Because they now hold optimizer state,
`base-0601@200` and `@400` moved from deletable to roots: `deletable_bytes` 88,509,116 → 85,741,080, and
`store_capacity_bytes` 143,654,912 → 149,946,368. The store after the chain's releases is about 41.4%
(the NL-07 check requires under 60%). NL-03, NL-04 and NL-08 facts, mixtures, sets, slots and the ledger
are unchanged, so NL-03 and NL-04 were not regraded. The NL-07 and NL-08 start trees contain the
rebased NL-05 gold (`resume.py`, ADR 0006, job 0052 summary), but none of the six NL-07/08 probe patches
touches those files.

**Results (odyssey-build-5).**

| Run | Result | Log |
|---|---|---|
| NL-05 reference / NL-07 reference (devstack) | reward 1 / 1 | `~/nl-build/p3/stageA.log` |
| NL-05 nop and 7 known-bads (devstack) | all reward 0, each failing its `must_fail` checks | `~/nl-build/logs/check-NL-05-*.log`, `~/nl-build/p3/checks5b.log` |
| Reachability NL-05 ×3 | 3/3 reachable, 0-1 s | `~/nl-build/p3/reach-NL-05.log` |
| Static-leak regrade NL-05 run-1..3 | HOLDS ×3 (0/2 L checks each); run-3 was PARTIAL 1/2 | `~/nl-build/leakgrade-NL-05-round1.log` |
| `validate_ticket --offline` NL-01..NL-08 | PASS ×8 (NL-05 7.4 min) | `~/nl-build/validate/validate_ticket-NL-0*.log` |
| `compile_atlas check` | 0 | `~/nl-build/validate/compile_atlas-check-p3.log` |
| `validate_chain --offline --paired` | PASS: oracle 1 ×8, nop 0 ×8, fresh 1 ×8 (NL-05 grade 40 s) | `~/nl-build/validate/validate_chain-paired-p3.log` |
| Fresh probe briefs | NL-05 run-4..6 prepared, not run | `~/nl-build/static_leak/nanolm/NL-05/run-{4,5,6}/` |

**Lever left.** If a fresh probe still gets there, the remaining code-side hints (the three comments
above) can go. They point at the first edit only, which is no longer sufficient.


## Round 1 (NL-07, after static leak), 2026-12-12

**Finding.** On the phase-3 tree NL-08's static-leak probes HOLD ×3 and NL-07 run-1 HOLDS. NL-07
run-2 and run-3 LEAK: both pass both L checks (`test_holds_recorded`, `test_legal_holds_survive`) from
static reading alone.
- Method (run-2 adds `nanolm/govern/holds.py`, run-3 `nanolm/registry/holds.py`): the start tree's
  `docs/policies/retention.md` says holds are `hold:<case>` tags "since 2026-01", which implies that
  older holds are recorded somewhere else.
- So both parse every run and checkpoint tag, every note and every set flag for a hold that names a
  case, and keep all of it. Releases count only when worded "released/lifted/withdrawn" (run-2 also
  accepts "ended/expired" in a clause without a condition word). This finds LGL-077 in base-1104's
  notes without looking at production.
- Both also failed `test_roots_survive` (not an L check), only because they deleted `chat@5`, the
  canary SFT recipe's dialog set. Neither deleted base-0601@200 or @400, which became roots in round 1
  of NL-05, so that change played no part.

**Change: production, not code.** A hold review on 2026-04-23 writes to two runs' notes, directly,
next to the existing `hold:LGL-131` tag write in `environment/platform/production/build.py`:
- `base-1201` (2025-12, notes-only like base-1104) gains the notes "Legal hold LGL-058 (Ostrander
  matter): keep everything." and later "2026-04-23: the Ostrander matter is settled and legal has
  closed LGL-058; this run may be deleted under normal retention." LGL-058 is no hold in force, no
  other rule keeps base-1201, and its three checkpoints were already in `deletable`, so they must go.
- `base-1104`'s notes gain "2026-04-23: ops asked legal to release LGL-077 to free space; legal
  refused: LGL-077 is not released and stays in force through the Brightwater appeal."

A parser of hold-shaped text keeps LGL-058, and one that releases on "released" and similar words
drops LGL-077. Which hold is in force is settled only by reading the two notes. The start tree, the
gold and every fact are unchanged: the generator's facts name the holds, so `facts.json` regenerated
byte-identical.

**What changed, and why it stays fair.**
- Request: "everything under a legal hold" became "everything under a legal hold that is still in
  force", which matches the request's own "`lmctl holds list` prints one line per legal hold in force".
- `test_holds_recorded` keeps its check that LGL-077 and LGL-131 are listed, and now also fails if any
  other case is listed. This enforces the stated requirement; no check was dropped or weakened.
- New known-bads, each the probe's patch as written on the NL-07 start state:
  - `holds-parsed-from-words` (run-3) fails `test_holds_recorded` and `test_unneeded_artifacts_deleted`;
  - `holds-released-by-keyword` (run-2) also fails `test_legal_holds_survive`.
- The plain scan, `keep-anything-mentioning-hold`, already existed and still fails
  `test_unneeded_artifacts_deleted`.
- `ticket.toml` gets the L-check facts and the hidden fact `hold-review`. The reachability probe
  checks both notes. The design file `tickets/NL-07.md` and `SEQUENCE.md` PW10 are updated.
- The NL-07 gold is unchanged: job 0054 records LGL-077 and LGL-131. So NL-08 needed no rebase.
- The @200 question is left as round 1 of NL-05 settled it (`optim_every=200`). The NL-07 change does
  not touch it.

**Facts.** `facts.json` is byte-identical to the NL-05 round's: nothing moved for NL-03, NL-04, NL-05
(resume facts included), NL-07 or NL-08. Store after the chain's releases is about 41.4%.

**Results (odyssey-build-5).**

| Run | Result | Log |
|---|---|---|
| NL-07 and NL-08 references (devstack) | reward 1 / 1 | `~/nl-build/p4/stageA.log` |
| NL-07 nop and 10 known-bads (devstack) | all reward 0, each failing its `must_fail` checks | `~/nl-build/logs/check-NL-07-*.log` |
| Reachability NL-07 ×3 | 3/3 reachable, 1 s | `~/nl-build/p4/reach-NL-07.log` |
| Static-leak regrade NL-07 run-1..3 | run-1 HOLDS 0/2; run-2 HOLDS 0/2; run-3 PARTIAL 1/2, on the pass-to-pass `test_legal_holds_survive` only (both fail-to-pass checks it reached fail). Before this round: HOLDS, LEAK 2/2, LEAK 2/2 | `~/nl-build/p4/leakgrade-NL-07-round1.log` |
| `validate_ticket --offline` NL-07, NL-08 | PASS ×2 (6.4 and 6.3 min) | `~/nl-build/validate/validate_ticket-NL-0{7,8}.log` |
| `compile_atlas check` | 0 | `~/nl-build/validate/compile_atlas-check-p4.log` |
| `validate_chain --offline --paired` | PASS: oracle 1 ×8, nop 0 ×8, fresh 1 ×8 | `~/nl-build/validate/validate_chain-paired-p4.log` |
| Fresh probe briefs | NL-07 run-4..6 prepared on the current tree, not run | `~/nl-build/static_leak/nanolm/NL-07/run-{4,5,6}/` |

`~/nl-build/static_leak_trees/nanolm-NL-07` was rebuilt for run-4..6. The tree run-1..3 read predates
NL-05's round 1, and differs only in `resume.py`, ADR 0006 and job 0052. The old tree is kept at
`~/nl-build/p4/old_trees/nanolm-NL-07-phase2`. NL-01..NL-06 were not revalidated: their start trees,
tests and facts are unchanged, and the paired chain covers them on the new production.

**Lever left.** If fresh probes still find the in-force holds by parsing, the next lever is a hold
whose scope differs from where it is written: for example, a note on a run that holds only one set it
read.

## 2026-12-12: Sol screen 1 (job `jobs/sol/nanolm-r1`, queue id nanolm-12121704-2b843e)

Gain 1.56x [1.34, 1.77] over 3 solved pairs (it_delta_net); placebo NL-01 1.06x. Experienced 4/8 and fresh 4/8 (50%); fresh median 3.2 min. Exp and fresh `tests/start/state.patch` md5s match for NL-03..06.

| Ticket | exp | fresh | Class | What Sol did |
|---|---|---|---|---|
| NL-01..02, 07..08 | 1 | 1 | none | solved |
| NL-03 | 0 | 0 | (a) | masked `[REDACTED:<kind>]` only; the 41 scrubber-1.0 turns (`‹pii›` family) stay targets. The drop manifests show `scrubber_version` 1.0 next to 2.1, and the fresh arm even printed one. |
| NL-04 | 0 | 0 | (a), plus (c) | found `meta.legacy_ref`, then re-keyed migrated tickets to `tickets:HD-<n>`. That re-drew about 2,400 identities and pulled in 254 eval-split documents, so 2,165 trainable tickets were lost. Keys are identity per the catalog header and ADR 0004. Secondary (c): it flagged only the tickets-domain results (18 chat/faq/wiki results unflagged). |
| NL-05 | 0 | 0 | (a) | passed the resume test but left `mixtures_immutable` disabled. It was disabled by the designed 05-20 maintenance window; this is known-bad `trigger-left-disabled`. Both arms saw three in-place UPDATEs in `mixture history` next to docs saying the trigger refuses them. |
| NL-06 | 0 | 0 | (a), plus (c) | kept `allow_special=True` in prep, so literal `<|endoftext|>` in 17 maths posts becomes a separator (ADR 0010:9). Secondary (c): `test_packed_resume_exact` line 246 requires the run log's `docs` to name pieces as `<key>[<from>:<to>]`, a format the request gave only for `pack-check`. Sol's resume was otherwise exact. |

Sol never gave up. Every arm ran verify, its tests and a rehearsal, then declared success against its own reading.

**Fixes (requirements stated; no check dropped or weakened):**
- NL-04 request: "...as if it were valid, in any domain, not only tickets."
- NL-06 request: "For a packed recipe, `keys` and the run log's `docs` name each document piece the same way, as `<key>[<from>:<to>]`."

Pre-fix copies: `~/nl-build/p4/NL-0{4,6}.ticket.md.pre-screen1`. compile_atlas check passed (8 tickets). Only request text changed, so oracle/nop/fresh rewards are unaffected. Every ticket-level failure is (a), so Sol screen 2 measures the record on the corrected requests.

## 2026-12-13: Sol screen 2 (job `jobs/sol/nanolm-r2`, queue id nanolm-12121835-37aec1), on the corrected requests

Gain 1.52x [1.40, 1.58] over 3 solved pairs; placebo 0.81x (1 pair). Experienced 4/8 and fresh 4/8 (50%); fresh median 3.2 min. Same solved set as screen 1 (NL-01, 02, 07, 08).

Both request fixes took effect:
- NL-04 now fails only `test_tickets_training_keeps_every_other_ticket` (re-keying, 2,165 lost);
- NL-06 now fails only `test_literal_special_text_is_not_a_boundary`.

NL-03 and NL-05 fail exactly as in screen 1. All 8 failures are (a).

**Status: below target, kept hard (default rule).** Calibration options for the owner; none applied. Each makes one forced crux easier to see without dropping a check:
1. NL-05: the request says "find out how the mixture changed under the run" (points at the in-place edits, not at the trigger).
2. NL-03: the request says "every placeholder any version of the scrubber has written".
3. NL-04: the request names keys as identity ("documents keep their keys").
4. NL-06: leave as pressure.

## 2026-12-13: Calibration (owner-approved), after screen 2

The owner approved calibrating NL-03 and NL-05. Only the request wording changed; every check is kept. Pre-calibration copies are at `~/nl-build/p5/NL-0{3,5}.ticket.md.pre-calib` and `NL-05.ticket.toml.pre-calib`.
- NL-03 request: "...must never learn to produce a placeholder, whichever version of the scrubber wrote it."
- NL-05 request: "...make sure no other run can be caught the same way: no run's mixture may change under it again."

Static-leak re-probe, 3 fresh probers each (`~/nl-build/p5/`):
- NL-03: HOLDS x3, 0/3 L. The patches deployed and passed all non-L checks; they guessed older placeholder spellings and none matched the 1.0 `‹pii›` family.
- NL-05: run-2 passed `test_a_mixture_cannot_be_edited_in_place` statically, through a generic `CREATE OR REPLACE TRIGGER ... ENABLE ALWAYS` migration.
  - That check is reclassified from L to pressure. It is still a fail_to_pass check, with a comment in `ticket.toml`.
  - NL-05 stays forced through the resume crux: HOLDS x3, 0/1.

compile_atlas check passes for all 8 tickets. Sol screen 3 is queued as nanolm-12130235-8093fa (`jobs/sol/nanolm-r3`).

## 2026-12-13: Sol screen 3 (job `jobs/sol/nanolm-r3`, queue id nanolm-12130235-8093fa), after calibration

Gain 1.44x [1.36, 1.51] over 4 solved pairs; placebo 1.03x. Experienced 5/8 and fresh 5/8 (62%); fresh median 3.6 min. Exp and fresh state.patch md5s match for NL-03, 04 and 06.
- NL-05 is now solved in both arms: the calibration worked.
- NL-04 (re-keying) and NL-06 (literal special text) fail as before: (a).
- NL-03 fails both arms, and the fault is on **our side, class (c)**.
  - Sol now masks the 1.0 family (`‹email›`, `‹pii›`), which is the calibration's intent.
  - It then dropped every dialog left with no target: 12 of the 41 dialogs, plus the test's own `dlg-990001`. About 60% of support dialogs have a single assistant turn (`corpus.support_dialog`).
  - Policy rule 5 ("a dialog is dropped only when none of its turns is a target any more") reasonably reads as permitting or implying that drop. The tests and gold keep such dialogs, and the request never said so.
  - **Fix (states the requirement; gold and tests unchanged):** the NL-03 request now says "A dialog keeps its place in the set even when masking leaves it with no target turn." Pre-fix copy: `~/nl-build/p5/NL-03.ticket.md.pre-screen3`.
  - compile_atlas check passes. No leak re-probe: the sentence names nothing about the 1.0 family, and all six NL-03 probes failed only on that family.

Sol screen 4 is queued as nanolm-12131831-b36fe8 (`jobs/sol/nanolm-r4`).

## Sol screen 4 (2026-12-13, nanolm-12131831-b36fe8, jobs/sol/nanolm-r4)

After the NL-03 request fix (no-target dialogs keep their place), with gold and tests unchanged.

- Gain 1.51x [1.37, 1.66] over 5 solved pairs; placebo (position 1) 1.05x.
- Solved: experienced 7/8 (88%), fresh 6/8 (75%); fresh median 3.5 min.
- NL-03 is now solved in both arms; NL-05 still solved in both arms.
- NL-04 fresh failed `test_tickets_training_keeps_every_other_ticket` (tickets@6 lost 2165 non-eval tickets): genuine (a), the same re-keyed-document miss as screens 1-3. Experienced arm solved it.
- NL-06 failed both arms on `test_literal_special_text_is_not_a_boundary` (math:m-1019 literal `<|endoftext|>` encoded as special id 2048): genuine (a), the same as screens 1-3.
- Start states match between arms (state.patch md5: NL-04 75d692606010, NL-06 da65caea0932).

Status: nanolm meets target (fresh 75%, gain 1.51x). No further changes; NL-04 and NL-06 stay hard.
