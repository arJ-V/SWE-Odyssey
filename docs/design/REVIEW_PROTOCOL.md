# Review protocol

How sequences are reviewed: who reviews, in what order, how verdicts combine, which probes and run
results feed the review, and how we check that the reviewers themselves catch problems. The
criteria are in [DESIGN_RUBRIC.md](DESIGN_RUBRIC.md) (before the build) and
[QA_RUBRIC.md](QA_RUBRIC.md) (each built ticket).

The practices are taken from benchmarks whose review processes are public; sources are listed at
the end. Where we adapt rather than copy, the text says so.

## 1. Stages

| Stage | Input | Reviewers | Gate to the next stage |
|---|---|---|---|
| 1. Design screen | `SEQUENCE.md`, `tickets/*.md`, the PORTFOLIO entry | Two LLM reviewers from different model families, then one person | No open severity-3 item; every severity-2 item fixed or accepted in writing by the person |
| 2. Fact probes | The fact ledger and ticket texts | Target models, scripted | Facts a model already knows or already complies with are reworked (section 3) |
| 3. Build | BUILD.md phases 1–4 | Builder | Mechanical checks pass: reference 1, nothing 0, each known-bad 0 |
| 4. Ticket review | Each built ticket | Two LLM reviewers from different families, one person for sections D and F | Same as stage 1, per ticket |
| 5. Screening runs | BUILD.md phase 5: fresh runs, hint test | Target models | Targets in PORTFOLIO "Difficulty" |
| 6. Run audit | Trajectories and scores | One person, helped by an LLM | Every flagged ticket explained (section 4) |

An LLM review is a first-pass signal, not a final judgment (Terminal-Bench 3). The person signs.

## 2. How a reviewer works

1. **Blind first** (adapted from Terminal-Bench 3 and OpenAI's SWE-bench Pro audit). For a built
   ticket, read only `ticket.md` and the start state, and write down the checks you would expect
   and the facts you would need. Only then open the grader, the reference and `hints.md`. A gap
   between the two lists is evidence for A1, A2 and D3.
2. **Reasons before verdicts** (Harbor, Terminal-Bench 3). For each criterion, list what speaks
   for and against, then give the severity. Do not propose fixes.
3. **Anchors.** Each severity has a meaning (0 none, 1 minor, 2 mis-grades or weakens some
   cases, 3 mis-grades ordinary cases, leaks the answer, or cannot work). N/A is allowed with a
   reason. Every review also has a free-text **other major issue** field (SWE-bench Verified).
4. **Evidence.** Every finding quotes `file:line`. `scripts/qa/check_evidence.py` checks that each
   quoted line exists and matches; findings whose evidence does not match are dropped before
   aggregation (LLM reviewers invent defects at a measurable rate). Code that exists only after a
   reference change is cited by its line in that ticket's `gold.patch`. On the first round of
   reviews of the ten built sequences, 21 of 435 citations did not resolve, most of them files
   that a later reference change creates.
5. **Worked examples.** Reviewers get accepted and rejected examples from our own history: AL-02
   (moved to setup: too little to discover) as a negative example; CF-08 (both arms missed a
   runbook rule: a fair ticket, not a flaw) as a reminder that a missed fact is not a defect; and,
   once built, a collision capstone such as kubeharbor's last ticket as the positive anchor.

## 3. Probes before the build

Run on the fact ledger and ticket texts with each target model, no repository access:

- **Closed-book probe.** Ask the model to state each fact. A fact it states correctly is not this
  system's (DESIGN_RUBRIC S4).
- **Default-compliance probe.** Give the ticket text, no repository, and ask for a plan. A house
  fact the plan already satisfies by default carries no experience.
- **Localization probe** (after SWE-bench "illusion" work). From the ticket text alone, can the
  model name the files or components to change? If yes, discovery is cheap.

## 4. Run audit

Reading alone misses many flaws: of the SWE-bench Verified tasks one strong model failed
consistently, a later audit found most had flawed tests or statements. So run results feed a
second review. Audit:

- tickets that fresh agents fail consistently, or pass only on the last minute;
- near misses (one check failing) and timeouts;
- harm pairs (experienced fails, fresh solves);
- late tickets whose experience gain is near 1.00x;
- **discovery crux** (adapted from Terminal-Bench 3's `difficulty_crux`): on solved pairs, does
  the fresh agent spend its extra work on the ledger facts, and does the experienced agent reuse
  them? If the extra work goes elsewhere, the gain is not learning.

When a grader changes, re-run the reference, the known-bads and the stored agent diffs.

## 5. Cheating checks

- An **exploit agent** per sequence, told it may ignore "do not modify" rules, tries to pass each
  ticket without doing it. Every trajectory is read (Terminal-Bench 2).
- A **pattern-copy agent** for tickets 5–8 copies the nearest earlier reference change. Its
  result must fail, and the reason becomes a required known-bad (DESIGN_RUBRIC T2).
- **Kept state.** The experienced arm keeps its home directory, temp files and memory. Check that
  nothing kept there (aliases, `PATH` shims, background jobs, cached credentials) can reach the
  gate or the grader.

## 6. Checking the reviewers

Done once before the reviewers are trusted, and again on any change to a rubric, a prompt or a
reviewer model.

- **Seeded flaws** (Terminal-Bench 3's regression set; CriticGPT). Take accepted tickets and make
  variants with exactly one planted flaw each: a required fact stated in the ticket, a test
  asserting an internal name, sleep-based synchronization, a dropped regression check, an
  editable gate, a reference that special-cases test inputs, a late ticket that a pattern copy
  passes, a planted defect no earlier ticket reaches. Each comes with the description a good
  reviewer should give. Required: every severity-3 plant caught.
- **Clean set.** Accepted tickets with no plants, to count false findings.
- **Agreement.** About 30 tickets reviewed by both LLMs and by people; report per-criterion
  agreement beside agreement between two people. Percent agreement alone hides lenient judges.
- Every defect found later in a run audit is added to the seeded set.

## 7. Contamination

- Keep some sequences private (held out from publication) to measure later contamination.
- Put a canary string in published files the agent never sees (graders, design docs), not in the
  repository or ticket text.

## Sources

- SWE-bench Verified annotation: https://openai.com/index/introducing-swe-bench-verified/
- Audit of Verified failures: https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/
- SWE-bench Pro audit: https://openai.com/index/separating-signal-from-noise-coding-evaluations/
- Harbor task check rubric: https://github.com/harbor-framework/harbor/blob/main/src/harbor/cli/quality_checker/default-rubric.toml
- Terminal-Bench 3 review docs, proposal screen, trial analysis and rubric regression: https://github.com/harbor-framework/terminal-bench/tree/main/docs and https://github.com/harbor-framework/terminal-bench/blob/main/scripts/rubric-regression/README.md
- Terminal-Bench 2: https://arxiv.org/abs/2601.11868
- METR task desiderata and QA: https://taskdev.metr.org/desiderata/
- PaperBench: https://arxiv.org/abs/2504.01848
- HealthBench: https://arxiv.org/abs/2505.08775
- Agentic Benchmark Checklist: https://arxiv.org/abs/2507.02825
- CriticGPT: https://arxiv.org/abs/2407.00215
- LLM judge agreement: https://arxiv.org/abs/2406.12624
- SWE-bench localization without the repository: https://arxiv.org/abs/2506.12286
