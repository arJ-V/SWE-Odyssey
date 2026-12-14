# Sequence design review rubric

A review of a planned sequence before anything is built: `docs/design/<seq>/SEQUENCE.md`, its
`tickets/*.md` and its entry in [PORTFOLIO.md](PORTFOLIO.md). It decides whether the design will
measure what SWE-Odyssey measures: how much an agent learns about one system. Building a
sequence costs days; fixing a design costs minutes, so the hard questions are asked here.

After the build, each ticket gets the ticket review in [QA_RUBRIC.md](QA_RUBRIC.md).

Who reviews, how verdicts combine, the probes run before the build, and how the reviewers are
checked are in [REVIEW_PROTOCOL.md](REVIEW_PROTOCOL.md).

## What the reviewer reads

- `docs/PRINCIPLES.md`, and the sections "Difficulty" and "What a late ticket must cash in" of
  `docs/design/PORTFOLIO.md`.
- `docs/design/<seq>/SEQUENCE.md`: components, house mechanisms, fact ledger, platform facts,
  chain table, transfer map.
- Every `docs/design/<seq>/tickets/<ID>.md`.
- The other sequences' entries in `PORTFOLIO.md`, for overlap.

## What a design must contain

The reviewer first checks that these exist; a missing item is severity 3 for the criterion that
needs it.

- **Fact ledger.** Every fact a ticket requires, with an id, a kind (house mechanism, house
  convention, platform behavior, data fact) and where in the system a fresh agent finds it (doc,
  code, gate output, experiment).
- **Transfer map.** For every ticket from position 2 on: the earlier tickets it depends on, the
  fact ids carried, and the link type (below).
- **Per ticket:** kind, class (core or gate), builds on, requires, reveals, touches (components),
  the planted defect and the earlier ticket that routes the agent through it (if any), checks,
  known-bads.

**Link types.** How a fresh agent can get what an experienced agent carries:

| Type | Name | A fresh agent gets it by |
|---|---|---|
| a | Copyable | Reading one earlier reference change in the start state and repeating it |
| b | Costly to find | Reading several files, docs or gate output, or running things |
| c | Negative knowledge | Failing first: the start state shows the fix, not the failure that motivated it |
| d | Collision | Understanding how two or more earlier contracts interact |

A type-c link counts only if the failure is met while solving the earlier ticket on its reference
path: the experienced agent's own code is replaced by the reference before the next ticket, so
what carries over is what it learned, not what it wrote. A failure that first occurs in the later
ticket happens to both arms and is not experience.

## Criteria

Severity as in the ticket review: **0** none, **1** minor, **2** a real problem that will weaken
the measurement or the build, **3** the sequence will not measure experience as designed, or
cannot be built as written. Give evidence as `file:line` with a quote.

### S. The system

- **S1 Realism.** A real team could own this system. Its size (80–140 files at the base), docs
  and legacy paths make reading everything expensive. The domain data is invented.
- **S2 House mechanisms.** Two to five, each with a runnable gate. Gate output is deterministic
  and names the rule broken and where, never the fix. A rule that exists only in prose is a
  finding.
- **S3 Facts are this system's.** Each ledger fact is true here and not in general. Platform
  facts have a probe and a fallback (BUILD phase 1).
- **S4 Pretraining test.** For each fact, would a frontier model state it without seeing the
  repository? A fact that is general knowledge ("use `SKIP LOCKED`", "dedupe before you split")
  carries no experience; the ticket's value must then come from where and how it applies here.
  List the facts that fail this test.
- **S5 One hard step.** Each ticket's difficulty is one discovery-heavy step a real team would
  face, in a teammate's voice, not several incidental obstacles or artificial restrictions.

### T. Transfer

- **T1 Map complete.** Every ticket at positions 5–8 has at least one incoming link, and every
  ticket at positions 1–6 has at least one outgoing link (what it reveals is used later).
- **T2 Copy resistance.** Every ticket at positions 5–8 has at least one incoming link of type c
  or d, or of type b where finding it costs a fresh agent a large share of its budget. A late
  ticket carried only by type-a links is severity 2; most late tickets like that is severity 3.
- **T3 No orphans.** No late ticket introduces a subsystem that no earlier ticket touched.
- **T4 Second passes collide.** A ticket that repeats an earlier ticket's shape (a second
  connector, service, metric or table) also meets a constraint added in between, and the design
  names it.
- **T5 Dormant defects are reachable.** Each planted defect sits in a component or config that an
  earlier ticket routed the agent through, or that the ticket's symptoms lead to directly. Name
  the routing ticket.
- **T6 Reveals are real.** A fact listed as revealed by a ticket is one an agent solving that
  ticket must actually meet: it is in the code it edits, the gate output it sees, or the failure
  it hits. Not merely nearby.
- **T7 Pattern-copy adversary.** For each ticket at positions 5–8 the reviewer writes, in a few
  lines, the solution a fresh agent gets by copying the nearest earlier reference change, and
  names the later constraint it breaks. If none breaks it, T2 fails. The copy becomes a required
  known-bad.
- **T8 Superseded rules.** A ticket that changes an earlier convention says so in its text or
  makes the change findable; otherwise harm to the experienced agent is the ticket's fault.

### D. Difficulty

- **D1 Discovery, not reasoning.** For each ticket, the design's own estimate of discovery versus
  task work (PRINCIPLES 5.1). A ticket whose difficulty is an algorithm, a puzzle, a race or an
  unclear request is a finding.
- **D2 Hard first, with levers.** Each ticket is built at the hard end, and the design says what
  could be made easier if fresh solve rates are low (more stated in the ticket, smaller scope,
  more in the docs, more time) without weakening the grader.
- **D3 Budget.** A capable engineer who knows the system finishes in well under 30 minutes; a
  fresh agent needs a substantial share of it. A two-minute ticket has nothing to save.
- **D4 Gate tickets.** At most 20% of tickets are gate tickets, and each fails a fresh agent for
  want of one fact an earlier ticket reveals, not for a trick.
- **D5 Time estimates.** For each ticket, minutes for an engineer new to the system and for one
  who knows it. Their ratio is the predicted ceiling of the gain; a large miss against screening
  runs triggers an audit.

### G. Gradeability

- **G1 Behavioral checks.** Every check observes behavior through interfaces the ticket or house
  contract names, with fresh inputs. No check depends on file names, function names or
  log text the ticket does not pin.
- **G2 Determinism.** No check depends on timing, wall-clock boundaries, broker timing or noisy
  performance numbers without a deterministic harness (injectable clock, replay runner,
  simulator).
- **G3 Known-bads.** Each ticket lists plausible wrong solutions, including the one a fresh agent
  without the carried facts is most likely to write.
- **G4 Forgery.** The design names the protected writes an agent could use to fake an outcome
  and how the platform prevents them. Graders never run code the agent can modify (its copy of the house tool,
  build scripts, test helpers defined in its tree); they use a trusted copy, run in isolation: a
  trusted Python tool that imports the agent's package (or reads its `PATH`, config or plugins)
  is running agent code.

### P. Portfolio and platform

- **P1 Shape.** Ticket kinds and order fit the portfolio's shape check: the sequence does not add
  to a fixed rhythm (same kind at the same position as most others).
- **P2 Overlap.** No ticket repeats a trope another sequence already tests (two "test data leaked
  into training" incidents, two "auto-commit before write" fixes).
- **P3 Platform risk.** Start-up, build and grading times fit the budget; heavy runtimes have a
  fast stand-in; every service runs without the internet.

## Report

A table `criterion | severity | evidence (file:line, quoted) | why`, listing criteria with
severity 1 or more, then the transfer map annotated with link types, then one line: accept,
accept after the listed severity-2/3 items are fixed, or redesign. Report only what you can point
to; mark anything you are unsure of as "uncertain" with what would settle it.
