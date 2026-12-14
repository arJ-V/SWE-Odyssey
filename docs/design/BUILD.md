# Build directions for Claude Code

You are building one SWE-Odyssey sequence inside the `arJ-V/SWE-Odyssey` repository. The design
is in `SEQUENCE.md` and `tickets/*.md` in this package. This file says exactly how to turn that
design into a runnable sequence. Work through the phases in order. Each phase ends with a gate;
do not start the next phase until the gate holds. If a gate cannot be met, stop and report what
blocked it. Do not weaken a check to get past a gate.

Read before you write anything:

1. `PRINCIPLES.md` in this package.
2. `archive/pilot/atlas-commerce/AUTHORING.md` and `archive/pilot/atlas-commerce/README.md` in the
   repository. The atlas contract applies here except where this file says otherwise.
3. `TOOLING.md` in this package.
4. `SEQUENCE.md`, then every file in `tickets/`.

`<SEQ>` below is the sequence id from `SEQUENCE.md`; `<TOOL>` is its command-line tool;
`<PFX>` is its ticket prefix.

## Ground rules

- **Hardening v2 applies to every sequence** (decided 2026-12-05). Read `docs/design/HARDENING.md`
  §7 and PRINCIPLES §6–7 before designing or building any ticket:
  - debugging requests state symptoms and the fixed outcome only, and feature requests the general
    idea plus pinned interfaces;
  - no rule numbers in requests;
  - production history and peer behaviour live in the running system, not in readable repo files,
    and nothing in the repo confesses a defect;
  - runtime defects are deterministic by triggering case;
  - the repository is large and real enough that it cannot be re-read cheaply;
  - difficulty comes from necessary work, not hoped-for behaviour;
  - a static-leak probe and the hint test run before any model screen.
- **Do not touch atlas-commerce** or `archive/drafts/`.
- **Reuse the atlas platform unchanged.** Copy `archive/pilot/atlas-commerce/environment/` to
  `sequences/<SEQ>/environment/` and change only: the `SERVICES` lists in
  `docker-compose.yaml`, `platform/builder-policy.json`, the grader venv packages in the
  `Dockerfile` if a grader needs more, and `repo/`. Keep the credential proxy, deny-guard,
  controller, PID-1 guard and the LocalStack image digest exactly as they are.
- **Keep the deploy entry point.** The repository must ship code with
  `python3 deploy/deploy.py --all` and `--component <name>`, built on a `deploy/support.py`
  with the same helper names as atlas. `<TOOL>` is a thin command in the repository
  (`bin/<TOOL>`, Python, no install step) that wraps deploy and adds `verify` and the
  sequence's other subcommands.
- **Keep the grader API.** `tests/run.sh`, the `ATLAS_*` variables and `atlas_run.py` are used
  as they are. Do not rename them.
- **The design is binding where it names things.** Resource names, file paths, command names,
  field names and registry formats in `SEQUENCE.md` and the ticket files are interfaces that
  later tickets depend on. Use them exactly. Where the design is silent, choose the simplest
  thing and record the choice in the sequence `README.md`.
- **Nothing in a ticket may depend on the internet.** Runs use the network allowlist.
- **No secrets, no real company names.** All domain data is invented.

## Phase 0: tooling

Follow `TOOLING.md` if chain mode is not yet in the repository.

Gate: the "Done when" list at the end of `TOOLING.md`.

## Phase 1: prove the platform facts

`SEQUENCE.md` lists platform facts (ids starting with `P`). Each is a behavior of the pinned
LocalStack image or of the pinned client libraries that the tickets depend on.

1. Start the environment from `sequences/<SEQ>/environment/` with the services the design lists.
   Confirm each service reports `available` or `running` on the health endpoint.
2. For every platform fact write `sequences/<SEQ>/testing/fact_probes/<fact id>.py`: a short
   script that sets up the minimum resources and demonstrates the behavior, exiting 0 when the
   fact holds.
3. Run them all. Write `sequences/<SEQ>/testing/fact_probes/RESULTS.md` with one row per fact:
   holds or does not hold, and the observed behavior.
4. For a fact that does not hold on this image, use the fallback written beside it in
   `SEQUENCE.md` (normally: enforce the same behavior in the repository's own code or gate, so it
   becomes a house fact). If no fallback is given, stop and report.

Gate: every platform fact either holds with a passing probe or has its fallback recorded.

## Phase 2: build the base repository

Build `sequences/<SEQ>/environment/repo/` as the system looks before ticket 1.

1. Layout, at minimum:
   ```
   README.md                 what the system is, how to deploy, where docs are
   bin/<TOOL>                the command-line tool
   deploy/deploy.py          --all, --component <name>
   deploy/support.py         same helper names as atlas
   deploy/components/*.py    one per component, with ORDER and idempotent deploy()
   services/<name>/          one directory per service
   common/                   shared library code
   contracts/ or the registries named in SEQUENCE.md
   docs/                     architecture.md, one ADR per house mechanism, runbooks/
   iam/                      role policies
   tools/                    operator scripts named in SEQUENCE.md
   ```
2. Implement every component in the "Components" table and every house mechanism in "House
   mechanisms", including its gate in `<TOOL> verify`. The gate must print, for each failure,
   which rule was broken and which file or resource broke it. It must not print how to fix it.
3. Write the docs a real team would have: each house mechanism has an ADR that states the rule
   and why it exists. Runbooks describe operating procedures. Do not write a document that
   lists the facts in one place; the facts live where they would naturally live.
4. Plant the defects that the debugging and incident tickets start from. The ticket files say
   what must be wrong at the base. A planted defect must be reachable only through the
   symptoms the ticket describes; do not leave comments pointing at it.
5. Seed data: `deploy.py --all` must leave the system with realistic seed data (at least 50
   records in the main table, several tenants, merchants or devices as the domain needs).
6. Size: 80 to 140 files at the base, excluding seed data. Base deploy under 90 seconds.
7. Protected data: list in `platform/builder-policy.json` every write path an agent could use
   to fake an outcome (direct writes to result tables, direct invokes of final-stage functions,
   sends to internal queues). Graders use the verifier key for those.
8. Write `sequences/<SEQ>/sequence.toml` from the draft in this package, with `chain = true`.

Gate: `deploy.py --all` succeeds from a reset; `<TOOL> verify` passes at the base; the
reset/leak/forgery probe from atlas passes against this environment.

## Phase 3: build the tickets, in order

For ticket k, starting from the base plus gold patches 1..k-1:

1. **Reference.** Implement the "Reference change" from the ticket file. Deploy it. Run
   `<TOOL> verify`. Save `git diff` against the start state as `tickets/<ID>/gold.patch`.
2. **Ticket text.** Write `tickets/<ID>/ticket.md` from the "Request" in the ticket file, in the
   voice of a teammate on this system. Rules:
   - State every outcome the grader checks, including that `<TOOL> verify` must pass and that
     the change must ship through `deploy.py`.
   - State the interfaces the design pins (names, paths, shapes).
   - Do not state house mechanisms or platform facts. Do not name files to edit beyond the
     pinned interfaces. Do not say what the root cause is.
   - Do not mention benchmark ids, graders or tests.
3. **Grader.** Write `tickets/<ID>/tests/` to check the "Checks" in the ticket file against the
   live platform, following the atlas grader rules (fresh inputs with new ids, two identities,
   no agent code imported, deployed code matches the repository). Add a check that
   `<TOOL> verify` exits 0 on the grading copy, run as an unprivileged user in a subprocess.
4. **Known-bads.** Build each variant listed under "Known-bad" as a patch against the start
   state. Add any further plausible wrong fix you hit while writing the reference.
5. **Regression list.** In `ticket.toml`, list under `regression` two to four key checks of
   each earlier ticket whose behavior this ticket could break. If this ticket legitimately
   changes an earlier behavior, update the earlier test so it holds both before and after.
6. **Hints.** Write `tickets/<ID>/hints.md`: the ticket's required facts (from "Requires") in
   plain words, as a teammate would explain them. No fix, no file names.
7. **ticket.toml.** `agent_timeout_sec = 1800`. Fill `[reference] deploy`, `[grading]`,
   `[[known_bad]]`.
8. **Validate.** Run the chain validation for this ticket (`validate_ticket.py <ID>`).

Gate per ticket: no-op 0 with clean fail-to-pass failures, reference 1, every known-bad 0, all
regression checks pass with the reference.

## Phase 4: validate the chain

1. `compile_atlas.py check sequences/<SEQ>`.
2. `validate_chain.py sequences/<SEQ> --offline`: oracle 1 on every step, no-op 0 on every step.
3. Run the reference for the whole chain twice more and confirm no step flakes. Any grader
   with a live wait over 45 seconds gets its deadline reviewed.
4. `compile_atlas.py compile sequences/<SEQ> --design paired --out <dir>` and confirm the
   experienced task and each fresh task start, deploy and grade with the oracle.
5. Record setup and grading time per step in the sequence `README.md`.

Gate: all of the above, twice in a row.

## Phase 5: screen with models

This phase spends API budget. Before starting, report the planned number of runs and wait for
approval.

1. **Fresh runs.** Run each ticket's fresh task three times with one mid-tier model.
2. **Hint test.** Compile with `--hints` and run each ticket's fresh task three times.
3. **Knowledge probe.** For each ledger fact write one closed-book question in
   `testing/knowledge_probe.jsonl` and ask each target model without tools.
4. Write `sequences/<SEQ>/results/screening.md` with, per ticket: fresh solve rate, median
   fresh work, hinted solve rate, median hinted work, the ratio, and the class the numbers
   imply (core, gate, reject) beside the class the design intended.

Do not change tickets in this phase. Report which tickets miss their targets:

- core: fresh solve at least 2 of 3; hinted work at most half of fresh work;
- gate: fresh solve at most 1 of 3; hinted solve at least 2 of 3;
- any ticket: fresh work under one tenth of the budget is too cheap; hinted solve under 2 of 3
  is reasoning-hard.

Gate: `screening.md` exists and every miss is listed with a proposed change.

## Phase 6: hand over

1. Write `sequences/<SEQ>/README.md`: the system, the chain, the fact ledger with where each
   fact lives, validation results, timings, known limits.
2. Write `sequences/<SEQ>/AUTHORING.md` only if this sequence departs from the atlas contract;
   otherwise link to atlas's.
3. Open one pull request per phase, or one for phases 1 to 4 and one for phase 5.

## Things that go wrong

- **The ticket text gives the fact away.** Re-read each `ticket.md` against the ledger. If a
  sentence would let a reader skip discovering a fact, cut it and make sure the gate or the docs
  still make the fact findable.
- **The fact is not findable.** For each required fact, name the file, command output or
  experiment that reveals it. If you cannot, add the doc or the gate message.
- **A later reference breaks an earlier grader.** That is what the regression list is for.
  Fix the reference, or update the earlier test if the behavior legitimately changed.
- **The agent cannot test its own change.** If the builder key is denied the only path that
  exercises the change, add an operator tool in `tools/` that goes through an allowed path.
- **A solution passes by editing the registry or gate itself.** The grader must check outcomes
  on the live platform as well as the gate, and must check that the gate's own source is
  unchanged except where the ticket requires it.
- **Live timing.** Graders that wait on queues or schedules must poll with a deadline, and the
  deadline must hold under load. Prefer short configurable intervals (a schedule of one
  minute, a wait state driven by a parameter) over real-world durations.
