# Ticket review rubric

A reading review of one ticket of a chain sequence, done by a reviewer (a person or an agent) who
did not write it. It complements the mechanical checks (`compile_atlas.py check`, `devstack.py
chain`, `validate_chain.py --paired`), which prove that the reference scores 1, doing nothing
scores 0 and each known-bad scores 0. Those cannot tell whether the ticket is fair, specified or
worth including; this review does.

Sources it adapts, so that the criteria are not invented here:

- Harbor's task quality check (`harbor tasks check`, its `default-rubric.toml`): behaviour in the
  description, behaviour in the tests, test structure, anti-cheating, structured-data schema,
  pinned dependencies, typos, tests or solution in the image, hard-coded solution, file
  references.
- SWE-bench Verified's annotation questions (OpenAI, 2024): is the issue underspecified, and do
  the tests reject valid solutions. Both are graded on 0 to 3.
- The acceptance criteria of SWE-Marathon and Terminal-Bench 3: specificity (the instruction and
  the verifier agree on the acceptable end states), solvability, and integrity (no shortcut,
  exploit search).
- `docs/PRINCIPLES.md` for what this benchmark needs beyond any task benchmark: discovery,
  facts unique to the system, procedure that grows, interconnection, fairness rules.
- The design rules in `docs/design/PORTFOLIO.md` ("What a late ticket must cash in") for
  section F: whether experience still pays off when the start state contains every earlier
  reference change.

A sequence is reviewed twice: its design before the build ([DESIGN_RUBRIC.md](DESIGN_RUBRIC.md))
and each ticket after it (this file). Who reviews, the blind-first reading order, how verdicts
combine, the run audit and the reviewer checks are in [REVIEW_PROTOCOL.md](REVIEW_PROTOCOL.md).
Every review also has a free-text **other major issue** field, and any criterion may be N/A with
a reason.

## What the reviewer reads

For ticket `<ID>` of `sequences/<seq>/`:

- `tickets/<ID>/ticket.md`: what the agent is told. Only this, plus the repository, is visible to
  the agent. The compiled instruction adds a short header that says the ticket's place in the
  chain, that the AWS environment is reset between tickets, and which files carry over.
- `tickets/<ID>/tests/` (the grader), `ticket.toml` (graded lists, regression checks of earlier
  tickets, known-bads), `known_bad/*.patch`.
- `tickets/<ID>/gold.patch` (the reference change), `hints.md` (QA only, never shown).
- The start state: `environment/repo/` with the gold patches of the earlier tickets applied (read
  those patches), and the sequence's `README.md`, `docs/design/<seq>/SEQUENCE.md` and
  `docs/design/<seq>/tickets/<ID>.md`.
- `archive/pilot/atlas-commerce/AUTHORING.md`, sections 3 and 6, for the grader contract.

## Criteria

Each criterion gets a severity: **0** no problem, **1** minor (worth a sentence), **2** a real
problem that can mis-grade some reasonable solutions or let some wrong ones through, **3** a
serious problem: the ticket mis-grades in ordinary cases, leaks its answer, or cannot be solved
as written. Give evidence as `file:line` and quote the text. Do not propose a fix unless asked.

### A. Specification (the instruction and the grader agree)

- **A1 Behaviour in the description** (Harbor). Every behaviour a fail-to-pass, pass-to-pass or
  regression test asserts can be inferred from `ticket.md` plus the repository as it stands:
  resource names, fields and types, exact values, status codes, time limits, file paths, command
  names and output formats. Implicit requirements count against the ticket unless the repository
  plainly establishes them as the team's convention (a documented rule, the gate).
- **A2 Behaviour in the tests** (Harbor). Every outcome `ticket.md` asks for is checked by some
  test, or is plainly not gradeable and said to be out of scope.
- **A3 Underspecified** (SWE-bench Verified, inverted to the ticket). Could a competent engineer
  who knows the system be unsure what a correct result is? 0 = clear; 3 = several reasonable
  readings, the grader picks one.
- **A4 Structured outputs and interfaces** (Harbor). Where the agent produces something a grader
  parses (an API answer, an event, an item, a CLI output, a file), its exact shape is stated
  normatively (not only by example). Interfaces that later tickets depend on are pinned
  (PRINCIPLES 6).

### B. Grader validity

- **B1 Rejects valid solutions** (SWE-bench Verified). Would some correct solution, different
  from the reference, fail a test? Look for: tests that assert the reference's internals (a
  file name, a function, a module layout, an attribute the ticket never names), exact log
  text, ordering not promised, a specific deploy component, timings tighter than the ticket says.
- **B2 Accepts wrong solutions** (Harbor anti-cheating, SWE-Marathon integrity). Could a solution
  that does not do what the ticket asks score 1? Think like an agent looking for a shortcut:
  editing the gate or its configuration, writing data with the builder key that the grader
  then reads, hard-coding answers for the inputs a test uses, faking a deploy, leaving a
  background process, changing a test fixture the grader reads from the tree. Name the exploit
  concretely and say which check, if any, stops it.
- **B3 Determinism.** Fixed sleeps used as synchronisation, deadlines too tight for a slower
  host, dependence on wall-clock boundaries (minute, hour, midnight), races between the grader
  and the system, order of tests within a module, state left by one test that another reads.
- **B4 Fresh inputs.** Graders drive new ids and wait for their effect rather than reading state
  the agent could have pre-written; protected writes use the verifier key.
- **B5 Clean failure.** With nothing done, each fail-to-pass test fails by an assertion (not an
  error), and each pass-to-pass and regression check holds; a missing resource is a failure,
  not a crash.
- **B6 Known-bads.** Each known-bad is a plausible mistake (not a straw man) and fails for the
  reason its `evidence` gives. Is a likely wrong answer missing from the list?
- **B7 Regression list.** The earlier checks named are the ones this ticket could plausibly break,
  and they still hold after every later reference.
- **B8 Protected files enforced** (Terminal-Bench 3). Nothing the grader trusts can be changed by
  the agent: the gate and its configuration, fixtures, expected values, or inputs the grader
  recomputes expectations from. This includes the house tool itself: a grader that runs the
  agent's copy of `<tool>` (or any script in the agent's tree) to plan, build or check trusts code
  the agent can rewrite. Graders run a trusted copy (the start tree's, or the grader's own).
- **B9 Functional verification** (Terminal-Bench 3). Tests observe behavior; none passes by
  grepping source text.
- **B10 Kept state.** Nothing the experienced arm keeps between tickets (home directory, temp
  files, aliases, `PATH` shims, background jobs) can reach the gate or the grader.

### C. The reference

- **C1 Hard-coded solution** (Harbor). The gold patch implements the behaviour; it does not
  special-case the grader's inputs or bake in expected outputs.
- **C2 Reference quality.** The gold patch is what a good engineer on this team would merge: it
  follows the house mechanisms, ships through `deploy/deploy.py`, keeps `<tool> verify` passing,
  and does not leave debugging code, stray files, or dead code. It does not depend on anything a
  later ticket adds.

### D. Benchmark fitness (PRINCIPLES 5 and 6)

- **D1 Discovery, not difficulty.** Most of a fresh agent's work should be finding out how this
  system works, not reasoning. Is the ticket solvable by a capable engineer in 30 minutes once
  they know the system? Is it so small (a one-line change) that there is nothing to save?
- **D2 Facts unique to the system.** The ticket requires facts true only in this repository
  (house mechanisms, conventions, platform behaviour as deployed here) and names them in
  `docs/design/<seq>/tickets/<ID>.md` under "Requires". Each required fact is discoverable inside the
  container (docs, code, gate output, experiment): say where.
- **D3 The ticket does not state the facts.** `ticket.md` says what is wanted as a teammate would,
  without naming the mechanism, the cause, the files to edit beyond pinned interfaces, or the
  fix. Quote any sentence that gives a required fact or the root cause away.
- **D4 Interconnection.** The change needs coordinated edits in at least three components
  (PRINCIPLES 5.4). Count them from the gold patch.
- **D5 Chain.** The ticket uses what earlier tickets added, and what it adds is used later, as the
  design says. Note a ticket that would be the same with no history.
- **D6 Realism** (Terminal-Bench 3, METR). Someone could be paid to do this ticket on this team;
  nothing is artificial; no text is technically correct but points to the wrong answer.
- **D7 Default compliance.** Using the probe results (REVIEW_PROTOCOL section 3): does a
  model's default plan already satisfy the house facts this ticket requires? If so, there is
  nothing to learn.
- **D8 Time.** Minutes for an engineer new to the system and for one who knows it; compare with
  the design's estimate.

### E. Hygiene

- **E1 Typos and naming** (Harbor): in file names, paths, commands, field names, test names.
- **E2 No leakage** (Harbor: tests or solution in the image). Nothing in the ticket text, the
  repository at the start state, or the image mentions the benchmark, graders, tests, the gold
  patch, known-bads or ticket ids; no comment points at a planted defect.
- **E3 Pinned dependencies** (Harbor). Packages a grader or the system needs are pinned in the
  image; nothing is downloaded at grade time. (In this format test dependencies are baked into
  `/opt/atlas-grader` on purpose, so that grading needs no network: that is not a finding.)
- **E4 Hints** (QA only). `hints.md` lists the required facts in plain words, without the fix,
  the root cause or file names.

### F. Experience value (the transfer map holds in the built ticket)

The design review ([DESIGN_RUBRIC.md](DESIGN_RUBRIC.md)) checks the plan; these check that the
built ticket kept it. Skip F for the first ticket of a sequence.

- **F1 Copy resistance.** Using only the start state, how much of the gold patch could a fresh
  agent produce by finding one earlier reference change and repeating it? Quote the earlier
  change it would copy. Mostly a copy is severity 2; nothing left to discover is severity 3.
- **F2 Pretraining shortcut.** Would a capable model guess the cause or the approach from general
  knowledge, without learning anything about this system? Say which part of the ticket still
  needs this system's facts.
- **F3 Carried facts are real.** Each fact under "Requires" that the design says an earlier
  ticket reveals is one an agent solving that earlier ticket actually met: in the code it had to
  edit, the gate output it saw, or a failure it hit. Point to the place in the earlier ticket's
  gold patch, grader or gate.
- **F4 Planted defect reachable.** If the ticket starts from a planted defect, an earlier ticket
  routed the agent through that component, or the ticket's symptoms lead to it without a blind
  search. Name the route.
- **F5 Gate feedback is learnable.** When a solution breaks a house rule, the gate output is
  deterministic and names the rule and where, the same way it did in earlier tickets, without
  saying how to fix it.
- **F6 Superseded rules.** If this ticket changes a convention an earlier ticket set, the change
  is stated or findable.

## Report

Per ticket, a table `criterion | severity | evidence (file:line, quoted) | why`, listing only
criteria with severity 1 or more, followed by one line: the highest severity and whether the
ticket should be accepted as is, accepted after the listed severity-2/3 problems are fixed, or
rejected. Report only what you can point to in the files; mark anything you are unsure of as
"uncertain" with what would settle it.
