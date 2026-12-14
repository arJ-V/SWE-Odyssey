# Grader scratch audit (chain sequences)

December 2026. The duckhouse fix found that its graders left scenario directories and grading-tree copies
in `/tmp` under names the next step's setup does not scrub. This audit checks every built chain sequence
for the same leak: grader or helper code that writes, outside the scrubbed prefix, anything the next
step's agent can read.

## What survives from one step's grading to the next agent's turn

A step is: setup.sh, the agent's turn, test.sh (grading). The next step's setup.sh runs before the next
agent. So grade-time state reaches the next agent only if the next setup leaves it in place.

| Where | Survives into the next step? | Why |
|---|---|---|
| main's `/tmp`, `/var/tmp`, `/dev/shm`, `/root`, `/srv`, any path outside the tree | **yes**, except the scrubbed names below | one container lives for the whole trial (SPEC.md 12.4) |
| `/tmp/odyssey-grade-*` | no | setup `scrub_outside_tree` (templates/setup.sh:84, compose/setup.sh:85) |
| `/tests`, `/solution`, `/logs/verifier` | no | emptied by the same scrub |
| `/var/lib/atlas-grader` (test.sh's work dir), `/var/lib/odyssey-run-homes` (compose run homes), `/tmp/odyssey-grade-home-<pos>` (nobody's run home) | no | removed by test.sh's cleanup trap and by setup's scrub |
| the working tree (`/app`) | no, except the memory files | rebuilt from the base tarball and state.patch (setup `rebuild_tree`) |
| `/memory` | yes, but graders never write there | |
| `/shared` | no | read-only in main, emptied by the controller at reset |
| `/run/atlas-ctl` | no | lib_ctl.sh removes each response after reading it |
| atlas platform: LocalStack (S3, DynamoDB, IAM keys, Lambda containers) | no | restarted at every reset with `PERSISTENCE=0`; Lambda containers removed |
| compose platform: Postgres rows, schemas, scratch databases, roles; Redis keys; NATS streams | no | every stateful service of every compose sequence is in its `[platform].reset` list and keeps its data on tmpfs; the restart happens in the next setup before the agent (featurely: redis; gatekeep, workdock: db; pgshift: db, replica, pgbouncer; relaybox: db, nats, customers; duckhouse: no services, its state is files) |
| grader-tool volumes (`/opt/<seq>-grader`) | n/a | read-only in main |

Consequences:

- **Only the main filesystem leaks.** Database rows, scratch databases, Redis keys and AWS objects that
  graders create and never drop die at the next reset; none of them is a cross-step leak.
- **Only the experienced arm is exposed.** A fresh-arm task is one step in new containers
  (SPEC.md 12.4), so there is no next agent. The leak therefore gives the experienced arm information
  the fresh arm never has, which biases exactly the paired comparison the design measures.
- The agent is root in main, so directory modes (`private_dir` 0700, grader-owned run homes) do not
  protect anything that survives into its turn.

## Severity

- **High**: expected values or reference outputs, or the graders' scenario data from which they follow.
- **Medium**: grader-made inputs: probe files planted into a copy, mutated configs, staged fixtures,
  logs of the graders' traffic. They show how earlier tickets were probed, and some of those checks run
  again as regression checks in later steps.
- **Low**: plain copies of the graded tree (the agent's own previous work, which forward-merge discards),
  trusted start-tree tools, stale credentials already revoked, empty directories.

## Platform-level sources (scripts/, not edited here)

| # | Where | What | Affects |
|---|---|---|---|
| P1 | scripts/atlas/grader_lib/atlas_grader.py:176 | `repo_copy()` makes `/tmp/atlas-copy-*`; `run_tool()` (:181-193) never removes the copy it makes when no `tree=` is passed, and a copy passed as `tree=` is the caller's to remove | all ten atlas sequences and terraplane |
| P2 | scripts/atlas/templates/compose/compose_grader.py:192-228 | `_mkdtemp` names `/tmp/atlas-copy-*` (`repo_copy`) and `/tmp/atlas-scratch-*` (`scratch`, `private_dir`, the fresh HOME of every `spawn` (:471) with its `process.log`, never removed by `stop`) | every compose sequence |
| P3 | scripts/atlas/templates/setup.sh:84, compose/setup.sh:85 | the scrub covers `/tmp/odyssey-grade-*` only, not `/tmp/atlas-*`, `/var/tmp`, `/dev/shm`, nor files owned by `nobody` or grader accounts | all |
| P4 | atlas_grader.py:192, :359 (and the sequence helpers that copy that env) | code under test runs as `nobody` with `HOME=/tmp`; anything it writes to `~` lands in `/tmp`. More generally, the agent's code, run by a grader on grader inputs, can copy those inputs into `/tmp`, `/var/tmp` or `/dev/shm`, and the next agent reads them: a deliberate exfiltration route that no sequence-side fix closes | all |
| P5 | scripts/atlas/grader_lib/atlas_run.py:46 | pytest runs with `--rootdir` in a TemporaryDirectory (removed), but a test that asks for `tmp_path` gets `/tmp/pytest-of-root/`, which pytest keeps (last 3 runs) | none after the FP-01 fix below |

## Findings per sequence

Line numbers are those of the files as they are after this audit's edits. The helper modules are
identical copies in every ticket's `tests/` (master in `testing/` where a sequence has one); one line
number covers all copies.

### duckhouse (fixed before this audit; verified)

All ten copies of `dh_lib.py` are identical to `testing/dh_lib.py`. Scenario, profile and floor
directories use `_root_dir` (`/tmp/odyssey-grade-*`, dh_lib.py:118); copies from `cg.repo_copy()` are
removed by `_drop_copy` (:132) and scratch homes by `shutil.rmtree` in `build`, `manifest`,
`floor_ducklint`; staging and warehouses live in the grader account's run home. No test file makes
scratch of its own. No `cg.spawn`. Residual: on an exception between `cg.scratch()` and its
`rmtree` (for example a failing `cg.run` launch) an `/tmp/atlas-scratch-*` holding a partial dbt target
survives (Low; closed by P2/P3 or by the same shim as the sequences below).

### featurely (fixed)

| Where | What survives | Severity |
|---|---|---|
| testing/fl_lib.py:844, :846 (`Sandbox`: `cg.scratch()` x2) | `FEATURELY_HOME` with the graders' landing data (staged entities and events), the offline DuckDB store, exports, scores; every test module makes one or more | **High** |
| tickets/FT-04/tests/test_ft04.py:145-151 (`reference` fixture) | a sandbox holding the start tree's churn scores and plan report: the values FT-04 compares against | **High** |
| fl_lib.py:92 `trusted_tree()`, :998 `keys_injective`, FT-03:205, FT-04:215, FT-05:453, FT-06:383, FT-07:370, FT-08:305 (`cg.repo_copy()`) | copies of the graded tree, with the start tree's tool | Low |
| FT-02:151, :194, FT-05:360, FT-07:275, :281 (`cg.scratch()`) | the graders' label files and training sets | Medium |
| fl_lib.py:912, :943, :954 (DuckDB children) | empty `tempfile.mkdtemp()` homes in `/tmp`, owned by nobody or featgrader | Low |

Redis databases the sandboxes flush and fill: reset at the next step.

### gatekeep (fixed)

| Where | What survives | Severity |
|---|---|---|
| testing/gk_lib.py:725 `edited_copy()`; callers GK-01:137, :179, :193, :208, GK-02:149, :182, :186, GK-08:191, :192, :218, :222 | copies with the graders' broken isolation policies, misspelt limits and other planted configs | Medium |
| gk_lib.py:387 `start_fleet()` (`cg.private_dir`) | `upstream.jsonl`: every request the gateway forwarded during grading | Medium |
| gk_lib.py:416 `start_gateway()` (`cg.spawn`, fresh HOME) | the gateway's `process.log` | Low |
| gk_lib.py:299, :319 | copies removed in `finally` | none |

Trusted builds and the handover live in run homes (removed). The database (gk schema, audit.events) is
reset.

### pgshift (fixed)

| Where | What survives | Severity |
|---|---|---|
| testing/ps_lib.py:406 `Candidate()` (`cg.repo_copy(owner=nobody)`) | the graded tree after the graders ran it: Rails `log/` and `tmp/` with the graders' load traffic and migrations | Medium |
| tickets/PS-01/tests/test_ps01.py:232 | a copy passed to `trusted_shiftctl` | Low |
| ps_lib.py:266 `copy_as()` | removed in `finally` | none |

Processes spawn with `home=` a run home (removed). Databases are reset.

### workdock (fixed)

| Where | What survives | Severity |
|---|---|---|
| testing/wd_lib.py:566 `Server` (`cg.spawn`, fresh HOME) | the app's `process.log` from grader sessions | Low |
| wd_lib.py:259 `_plain_copy()` (`/tmp/wd-copy-*`) | removed in `finally` by every caller; survives only a grader killed at its deadline (copy of the tree with the graders' probe extension, :805) | Low |

`cg.browser` removes its own directories; `cg.scratch_database` (WD-04:73) dies at the reset.

### auditlake (fixed)

`ag.run_tool(...)` without `tree=` leaves a copy per call (test_al04.py:176, AL-06:201, AL-08:244, :246;
Low). `lakecheck.py:537` `trusted_verify()`: a copy with the start tree's gate, never removed (Low). S3
objects the graders forge (AL-06:56, AL-08:231) die at the reset.

### claimsflow (fixed)

`cfg.py:443` `verify()` and `:486` `run_script()`: copies never removed (Low). CF-03:227-229 plants a
token-leaking handler into a copy (Medium). `cfg.py:417` warm-up mark `/tmp/cf-warm-<hash>` holding a
claim id (Low; the id is from a reset LocalStack).

### fleetpulse (fixed)

FP-01:78-79 writes the graders' 30 readings (`fp01-readings.json`) into a copy (Medium). FP-05:186-197
mutated rule and model files in copies (Medium). `fp.py:331` `run_tool` default copies and copies passed
to `run_script` (FP-03:199, FP-08:132) (Low). FP-01:75 asked for an unused `tmp_path` (empty
`/tmp/pytest-of-root/...`; nil).

### ledgerline (fixed)

`ll_helpers.py:534` `verify()` (`run_tool` default copy, or an edited copy the caller passes) and `:553`
`run_script()`: copies never removed (Low). `:647` `verify_trusted()` removes its copy, with any
`extra_edit` probe such as LL-06:128-133 (`probe_goodwill`), in `finally`: it survives only a grader
killed at its deadline (Medium, rare).

### marketfeed (fixed)

MF-05:155-171 rollout.yaml edits in a copy (Medium); `mfh.py:351` and `run_tool` default copies (MF-05:40,
MF-06:50) (Low).

### mediavault (fixed)

`mvlib.py:550-568`: `run_tool` default copy and a copy with the start tree's `gate/` (Low).

### newsdesk (fixed)

ND-04:276 plants a by-slug lookup into a copy (Medium); `nd_helpers.py:462`, `:499`, `:504` copies (Low).

### parcelgrid (fixed)

`pg.py:406` copies for scripts, PRC-02:158 `run_tool` default copy (Low).

### shipyard (fixed)

`sy.tree(edit=...)` (sy.py:93) copies with the graders' canary-sensitive, unhealthy and unqualified
handlers and manifests (SY-01:137, SY-02:144, SY-05:167-242, SY-06:41-57, SY-07:141, SY-08:185) (Medium);
SY-01:110 a 32 MB `catalogue.bin` per copy (Low, disk). `sy.py:73` `/tmp/sy-builder-*/credentials`: the
builder's AWS key, world-readable (Low: the key dies with the LocalStack restart). SY-04:305
`/tmp/sy-go-*` start signals (nil).

### tenantforge (fixed)

TF-07:176-183 rewrites the seed data in a copy to replay two tenants (Medium); `tfh.py:484`, `:492`,
TF-05:148 copies (Low).

### terraplane (findings only: being hardened on odyssey-build-4)

| Where | What survives | Severity |
|---|---|---|
| tickets/TP-05/tests/test_tp05.py:85 | `/tmp/tp05-*/delete.json`, the graders' deletion plan fixture, never removed | Medium |
| tickets/TP-04/tests/test_tp04.py:134 `guard_probe()` | a copy whose `stack.yaml` points at another stack's state key, never removed | Medium |
| tickets/TP-03/tests/test_tp03.py:30 | `/tmp/tp03-plan-*/plan.json`, the graders' trusted plan of prod/notify, never removed | Low |
| tp_lib.py:151 `trusted_tree()` | a copy with the start tree's tools, kept for the process and never removed | Low |
| tp_lib.py:176-187, :209-213 | removed | none |

Fix: apply the atlas shim below to `tp_lib.py` (all eight copies), and give `tp05-` and `tp03-plan-` the
`odyssey-grade-` prefix (or remove them after use).

### relaybox (findings only: v2 pilot on odyssey-build-2)

| Where | What survives | Severity |
|---|---|---|
| testing/relay_helpers.py:306 `Receiver` (`cg.private_dir`) | `requests.jsonl` and `receiver.out`: every webhook the system sent during grading, with the graders' scripted endpoints | Medium |
| relay_helpers.py:145 `hold()` (`cg.private_dir`) | the graders' lock statements and their output | Low |
| relay_helpers.py:388 `System.run_dir` (`cg.scratch`) and :408 (`cg.spawn` HOMEs) | each service's run directory and `process.log` | Low |
| relay_helpers.py:234, :240 `release()` | copies of the start and graded trees with their builds; their paths are stored in the run home's state file and reused by the regression checks, so they must outlive the run.sh process (an at-exit cleanup would break this) | Low |
| relay_helpers.py:209 | `/tmp/relay-trusted-*/relayctl`, the trusted build of the start tree | Low |
| relay_helpers.py:433 | `/tmp/relay-stubs-*`, Python stubs of the graded tree's protos | Low |
| relay_helpers.py:199-206, :560-565, :570-577 | removed in `finally` | none |

Fix: the compose shim below in `relay_helpers.py` (prefix only; no at-exit removal, because of
`release()`), and `odyssey-grade-` prefixes for `relay-trusted-` and `relay-stubs-` (the latter also
needs `dir="/tmp"`).

## Fixes made (sequence-side)

1. **Shim in every helper module** (atlas: `lakecheck.py`, `cfg.py`, `fp.py`, `ll_helpers.py`, `mfh.py`,
   `mvlib.py`, `nd_helpers.py`, `pg.py`, `sy.py`, `tfh.py`; compose: `fl_lib.py`, `gk_lib.py`, `ps_lib.py`,
   `wd_lib.py`), right after the platform import, synced into every ticket's copy. It wraps
   `ag.repo_copy` (atlas) or `cg.repo_copy` and `cg.scratch` (compose) so the directory they make is
   renamed to `/tmp/odyssey-grade-<original name>` before it is returned. The platform functions look
   these names up in their own module at call time, so `ag.run_tool`, `ag.run_repo`, `cg.run`,
   `cg.run_repo`, `cg.spawn`, `cg.private_dir` and `cg.repo_env` are covered as well as direct calls.
   The next step's setup removes all of it before the agent's turn, including what a grader killed at
   its deadline leaves behind. It is idempotent (marked `odyssey_grade`) and has no effect on paths
   inside the copy. There is deliberately no at-exit removal: some helpers share copies between run.sh
   and the regression checks (relaybox's `release()`), and the scrub already covers the whole prefix.
2. Targeted prefixes: claimsflow's warm-up mark (`cfg.py:417`), shipyard's builder credentials
   (`sy.py:73`) and start signals (SY-04:305), workdock's `_plain_copy` (`wd_lib.py:259`), featurely's
   DuckDB child homes (`fl_lib.py:912`, `:943`, `:954`).
3. FP-01:75: the unused `tmp_path` fixture removed.

Remove the shims once P1 and P2 are fixed in the platform.

Validation (odyssey-build-1, -3, -5, 6 December 2026): `validate_ticket.py` passes for one ticket of each
of the 14 edited sequences: AL-04, CF-05, FP-01, LL-06, MF-05, MV-04, ND-04, PRC-02, SY-04, TF-05, FT-04,
GK-01, PS-01 and WD-01 (nop 0, reference 1, every known-bad 0, no grader error). The edit is the same
in every ticket of a sequence. After a devstack `check` (reference graded), main's `/tmp` held only
`odyssey-grade-*` grader entries: FT-04 left 50 (copies, sandboxes, spawn HOMEs, DuckDB homes), CF-05
left 4 copies and the warm-up mark, WD-01 left 1 spawn HOME. Nothing was under `/tmp/atlas-*`, and
`/var/tmp`, `/dev/shm` and `/root` were untouched. The other entries were devstack's own `mktemp` and,
in workdock, a root-owned `node-compile-cache` written by setup's deploy, which is not grader
material.

## Recommendations for the platform (not done here)

1. `atlas_grader.repo_copy` and `compose_grader._mkdtemp` name their directories `odyssey-grade-*`
   (or setup also scrubs `/tmp/atlas-copy-*`, `/tmp/atlas-scratch-*`, `/tmp/atlas-browser-*`).
2. `atlas_grader.run_tool` removes the copy it made when no `tree=` was passed, as `run_repo` does;
   `compose_grader.stop()` removes a spawn HOME that `spawn` made itself.
3. test.sh's cleanup trap also removes `/tmp/odyssey-grade-*` once grading ends, so nothing waits for
   the next setup (and nothing is left after the last step for a post-hoc reader of the container).
4. setup.sh also removes, in `/tmp`, `/var/tmp` and `/dev/shm`, every file owned by uid 65534 or by a
   `[platform].accounts` uid. The agent works as root, so its own scratch stays; what code under test
   wrote while graders ran it (P4) goes. Better still, run code under test with a private `/tmp`
   (a mount namespace in `odyssey_drop.py`) and `HOME` set to a per-call scratch directory instead
   of `/tmp`.
5. A check in `validate_chain.py`: after the last oracle step, list main's `/tmp`, `/var/tmp`,
   `/dev/shm` and `/root` and fail on anything a grader made outside the scrubbed names.

## Platform fix (6 December 2026)

Recommendations 1 to 5 are done in the platform (PLATFORMS.md, "Grader scratch never outlives
grading"), for /tmp, /var/tmp and /dev/shm (not /root):

- P1, P2: `atlas_grader.repo_copy` and `compose_grader._mkdtemp` (`repo_copy`, `scratch`,
  `private_dir`, spawn HOMEs, the browser launcher) make `/tmp/odyssey-grade-*`; `run_tool`
  removes the copy it made; `stop` removes the HOME `spawn` made (`log_tail` keeps working from
  what `stop` read). Copies from `repo_copy` stay the caller's, with no at-exit removal (relaybox's
  `release()`).
- P3, P4: `templates/lib_scrub.sh`, in setup.sh and test.sh of both platforms, removes the prefix
  and every file of `nobody` or a `[platform].accounts` uid in the three directories.
- P5: `atlas_run.py`'s pytest root is `odyssey-grade-pytest-*`, with `--basetemp` inside it.
- Check: test.sh reports in grade.json `scratch_left` what is new in the three directories after
  grading and its scrub (a root-made grader file outside the prefix); `validate_chain.py` fails on
  it.

The per-sequence shims stay in place but no longer act: the platform functions carry the
`odyssey_grade` mark the shims test for, so the shims never wrap them. They can be removed at the
next edit of each helper module. The targeted prefixes (claimsflow, shipyard, workdock,
featurely) stay. Terraplane: `tp_lib.py` (all eight copies) `tp-plans-`, TP-03 `tp03-plan-` and
TP-05 `tp05-` now have the `odyssey-grade-` prefix; the TP-04 probe copy and `trusted_tree()` come
from `ag.repo_copy` and are covered by P1.
