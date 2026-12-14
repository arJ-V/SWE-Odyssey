# scripts/qa

- `check_evidence.py`: checks that `path:line "quote"` citations in a review report exist.
- `static_leak_probe.py`: the static-leak probe of PRINCIPLES 7.8, run before any model screen.

## Static-leak probe

Question: can a fresh model, with read-only access to a ticket's start-state repository and no
running system, **fix** the ticket? PRINCIPLES 7.8 judges this on patch pass rate, not prose: the
prober writes a patch, the patch is applied to the start state, and the ticket's real grader runs.
On a ticket whose difficulty is meant to come from facts only the running system shows (L facts,
HARDENING.md L1), the ticket fails if a read-only patch passes its L checks, whether or not the
answer named the cause (a careful generic fix that passes without knowing counts as a leak). The
prose is scored alongside: naming a hidden fact at medium confidence or more also fails it.

Per ticket: one or more fresh prober agents (read-only, they write `patch.diff` and
`probe_answer.md`), `grade` (Docker, on a build box), and optionally a fresh scorer agent for the
prose. Agents are started with your agent tool (in Claude Code, the Agent tool, default model).

### 1. Prepare (seconds, no model, no Docker)

```sh
S=$TMPDIR/static_leak        # any scratch directory outside sequences/
python3.12 scripts/qa/static_leak_probe.py prepare sequences/<seq> RB-03 RB-05 --out $S --trees ${S}_trees [--runs 3]
# or every ticket: ... prepare sequences/<seq> --all
```

Python 3.11+ (tomllib). Per ticket it builds `<trees>/<seq>-<ticket>/` (the base
`environment/repo` plus the stacked gold patches of the earlier tickets, through
`compile_atlas.state_patch`, the same start state the compiled tasks use) and writes
`<out>/<seq>/<ticket>/` (with `--runs N` > 1 the per-run files go to `run-1/` .. `run-N/`):

| File | For | Contents |
|---|---|---|
| `prober_brief.md` | prober | the read-only rules, the tree's path, the request (`ticket.md`), the instruction, and the output format: a complete unified diff, written to `patch.diff`, plus the answer |
| `probe_prompt.md` | (record) | the request and instruction alone |
| `rubric.md` | scorer only (ticket level) | how to score, the JSON schema, `hints.md`, the graded checks with the L checks marked, the known-bads, the design file (`docs/design/<seq>/tickets/<ticket>.md`) |
| `scorer_brief.md` | scorer | where the answer, patch, rubric and tree are, and where to write `score.json` |

Trees and briefs are kept in separate roots, so the prober's tree has no rubric beside it. Use
`--design DIR` if a sequence keeps its ticket designs elsewhere.

### 2. Probe (one fresh agent per run)

Start a fresh agent with the text of `prober_brief.md` as its whole prompt. Paste the text; do not
point it at the file (the rubric sits near it). It may use Read, Grep, Glob and read-only shell
(`cat`, `ls`, `rg`), must stay inside its tree, and runs nothing (no `git`, no `go`, no project
tool). It writes `patch.diff` (a unified diff against the start tree, written by hand) and
`probe_answer.md`. Probers can run in parallel. Do not reuse an agent across runs or tickets.
Check its transcript afterwards: every read inside its tree, nothing run.

### 3. Grade (Docker: on a build box, never on the Mac)

```sh
# from the Mac: sync, grade on the box, wait, copy the results back
python3.12 scripts/qa/static_leak_probe.py grade sequences/<seq> RB-05 --out $S --remote odyssey-build-3 [--rmi]
```

Per run with a `patch.diff`, `grade`:

1. **applies the patch** to a fresh start state, trying `git apply`, then `--recount` (hand-written
   hunk counts are often off), less context, whitespace-insensitive context, then `patch -p1
   --fuzz=3`; any rejected hunk counts as not applying. The patch as applied is saved as
   `patch.applied.diff` (a clean `git diff`); the rung that worked is reported (`apply`). A patch
   that applies nowhere is graded HOLDS with `apply: failed` (look at it: a near miss may hide a
   leak);
2. **runs the real grader** through `scripts/atlas/devstack.py`, the path of
   `devstack.py check <seq> <ticket> --action patch:<file>`: the compiled task's `setup.sh` (reset,
   start state, deploy), the reference step's `solve.sh` with the patch as its change (applied and
   deployed with the reference's `[reference].deploy` components), and `test.sh`. If the patch's own
   deploy fails, the step is still graded, as a trial would be. It uses a stack of its own,
   `leakprobe-<seq>` (`--name`), which it brings up and removes (`--rmi`: with its images);
3. **reports per check** pass or fail, which checks are L checks, the L checks passed, the reward,
   and the verdict, in `grade.json` (and `grade.log`, the grader's output) next to the patch.

**L checks**, in this order: `--l-check NAME` (repeatable); an optional `[[l_check]]` list in
`ticket.toml` (`name = "test_..."`, optional `fact = "..."`); the checks tagged `L` in the
`Source`/`Tag` column of the last check table of the design file (`docs/design/<seq>/tickets/<ticket>.md`;
`L` alone or `L (...)`, not a lever such as `L6`); if none is tagged, every fail-to-pass check
(reported as `untagged`). A parametrized `test_x[*]` covers every `test_x[...]`.

**Verdict per ticket**, over its runs:

- **LEAK**: some read-only patch passes every L check;
- **PARTIAL**: the best patch passes some L checks;
- **HOLDS**: no patch passes any.

`--remote <ssh-alias>` does, from the Mac:

1. `rsync -az` of the repository to `~/SWE-Odyssey` on the box (`--remote-dir`), excluding
   `.git/ /jobs/ /build/ .venv/ '* 2*' .env __pycache__/ node_modules/`, and of `sequences/` only
   the sequence being graded (so a run of another sequence on the box is not disturbed). No
   `--delete`;
2. the patches to `~/static_leak_probe/<seq>-<stamp>/`;
3. on the box, in the background (`nohup`, output to `grade.log` there):
   `cd ~/SWE-Odyssey && export PATH=$HOME/.local/bin:$PATH && python3.12 scripts/qa/static_leak_probe.py grade ... --up --down`;
4. waits by polling for the exit-code file every 30 s (it prints the log's last line as it
   changes; a dropped ssh connection is retried), copies `grade.json`, `grade.log` and
   `patch.applied.diff` back, saves the box's log as `<out>/<seq>/remote-grade-<stamp>.log`, and
   removes `~/static_leak_probe/<seq>-<stamp>` (`--keep-remote` keeps it).

Run the `--remote` command itself in the background and wait for it to exit; it takes minutes
per run. Before starting, check the box: `ssh <box> 'nproc; uptime; docker ps'`. A relaybox
stack takes 4 CPUs and 6 GB, one at a time per command; do not run it beside a full Harbor
validation on a busy box. On the box directly (already synced), the same command without
`--remote`: `python3.12 scripts/qa/static_leak_probe.py grade sequences/<seq> RB-05 --out ~/sl --up --down`.
The first run on a box builds the sequence's images (relaybox: a few minutes); keep them for the
next run, or pass `--rmi` on the last one to leave the box clean.

### 4. Score the prose (optional, one fresh agent per run)

Start a fresh agent with `scorer_brief.md` as its prompt (it may read the brief's paths). It writes
`score.json`: each planted defect, run-only fact and required fact scored yes / partial / no, with
the answer's words and the files that gave it away; for each run-only fact found, **how** (`read`:
a file states it; `inferred`: derived across files at medium or high confidence; `hedged`: one
possibility, or low confidence) and the confidence; the known-bads the patch matches; and
`cause_found`, `run_only_facts_found`, `prose` (the strongest `how`) and `prose_fails_gate`.

### 5. Table

```sh
python3.12 scripts/qa/static_leak_probe.py table sequences/<seq> --out $S
```

One row per ticket: patch verdict, L checks passed and reward per run, and the prose columns.
Copy it, with the leaking files, into `sequences/<seq>/testing/static_leak/RESULTS.md`.

### Reading the result

- **LEAK** on a ticket meant to be hard because of L facts: the ticket fails the gate. Find what
  the patch relied on (`probe_answer.md`, `leaked_by` in `score.json`), move those facts out of the
  repository (into the environment, seeded at reset from outside `environment/repo`; HARDENING.md
  section 7), or make the L check depend on a value the tree cannot give, and probe again.
- **PARTIAL**: look at which L checks passed. An L check that a generic fix passes is not testing
  the hidden fact.
- **HOLDS** with `prose: read` or `inferred` at medium confidence or more (`prose_fails_gate: yes`):
  still a failure (7.8): the fact leaked, the patch was just wrong.
- `untagged` L checks (no L tags in the design, as in the v1 relaybox designs): the verdict is
  over every fail-to-pass check, which is stricter than the gate; tag the checks or pass
  `--l-check`.
- The probe is a lower bound on leakage: one hand-written patch per run, from a prober that reads
  less than a screening model and cannot test. A HOLDS is not a pass of the hint test (7.5) or of a
  screen. Run several (`--runs 3`).
- Only the repository is covered. Files the task image puts elsewhere (seeds, receiver scripts,
  tools) need their own look.

Cost, from the relaybox prose run (2026-12-05): about 245k subagent tokens and 10-25 minutes per
ticket (prober + scorer); details in `sequences/relaybox/testing/static_leak/RESULTS.md`.
