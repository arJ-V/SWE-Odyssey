# Phase 0: chain mode and paired runs (do once per repository)

The atlas tooling assumes tickets are independent: any order is valid, every ticket passes from
the base alone, and two gold patches never touch the same file. The new sequences are chains: a
fixed order in which each ticket builds on the ones before it. This phase adds chain support and
the paired protocol to the existing scripts. Do it once. Skip it if
`python3 scripts/atlas/compile_atlas.py compile --help` already lists `--design paired`.

Read first: `archive/pilot/atlas-commerce/AUTHORING.md`, `scripts/atlas/compile_atlas.py`,
`scripts/atlas/validate_ticket.py`, `scripts/atlas/templates/`, `docs/SPEC.md`.

Do not change atlas-commerce's behavior. Every existing offline test in
`scripts/atlas/test_compile_atlas.py` must still pass.

## 0.1 Sequence flag

Add to `sequence.toml`, under `[sequence]`:

```toml
chain = true            # tickets form a fixed chain in the order listed below
tool = "ledgerctl"      # name used in the framing header only
```

`chain` defaults to `false`. atlas-commerce does not set it.

## 0.2 Stacked gold patches

When `chain = true`:

- Ticket k's `gold.patch` is a `git diff` against the base tree with the gold patches of tickets
  1..k-1 already applied, in `sequence.toml` order. Patches may touch the same files.
- `compile_atlas.py check` applies the patches in order to a scratch copy of
  `environment/repo/` and fails on the first one that does not apply cleanly. It no longer
  refuses overlapping files for chain sequences.
- A known-bad patch for ticket k is a diff against the same start state (base plus gold
  1..k-1), used instead of ticket k's gold.
- The start state of ticket k is always base plus gold 1..k-1, redeployed with
  `python3 deploy/deploy.py --all`. This is the existing `forward-merge-live` code state with
  the order fixed.

## 0.3 Orderings

When `chain = true`, `compile` accepts only orderings that are a prefix-closed run of the
canonical order: `T1`, `T1,T2`, ..., the full chain, or a single ticket `Tk` with its prefix
state (0.4). `--design williams`, `latin` and the other rotation designs are refused with a clear
message.

## 0.4 Paired design

Add `--design paired` to `compile`. For a chain of N tickets it writes N + 1 task directories:

- `<seq>__paired__exp`: one N-step task in canonical order. This is the experienced arm, run with
  `--resume-trajectory`.
- `<seq>__paired__fresh-<ID>` for each ticket: a one-step task whose setup builds the start state
  of that ticket (base plus gold 1..k-1, redeployed) and whose agent has no history. This is the
  fresh arm. Agent home, `/tmp`, `/memory` and repository memory files start empty.

Both arms use the same framing header. In the fresh task the header still says
"ticket k of N" so the instruction text is identical between arms.

Replace the hard-coded "atlas-commerce platform" in the framing header with the sequence's
`description` and `tool`.

## 0.5 Chain validation

Extend `validate-plan` and `validate_ticket.py`. When `chain = true` the conditions for
ticket k are, each from the ticket's start state:

1. no-op: reward 0; every fail-to-pass test fails cleanly; every pass-to-pass test passes.
2. reference: reward 1.
3. each known-bad: reward 0, with its `must_fail` checks failing.

The subset conditions (`--subset-sample`, `--others`) are refused for chain sequences.

Add a whole-chain check, `scripts/atlas/validate_chain.py <sequence> --work DIR [--offline]`:
compile the full chain, run it once with the oracle agent (every step 1) and once with the no-op
agent (every step 0), and print one line per step.

## 0.6 Regression lists

In chain sequences, `ticket.toml` gains:

```toml
[grading]
fail_to_pass = [...]
pass_to_pass = [...]
regression = ["LL-01:test_refund_posts_balanced_legs", ...]   # <ticket id>:<test name>
```

`regression` names key checks of earlier tickets. The generated `test.sh` runs those tests from
the earlier tickets' `tests/` directories (shipped into `/tests/regression/<ID>/`) and treats
them as pass-to-pass. A regression test must be safe to run after later tickets' references
are merged; the author of the later ticket updates the earlier test if the later ticket
legitimately changes that behavior.

## 0.7 Time budget

Default `agent_timeout_sec` for chain sequences is 1800. Keep `verifier_timeout_sec` at 600
unless a grader's live waits need more.

## 0.8 Hint files

Each ticket may carry `hints.md`: the ticket's required facts in plain words. It is never shown
in a normal run. Add `--hints` to `compile`: when set, the content of `hints.md` is appended to
the instruction under the heading "Notes from a teammate". This is used only for the hint test.

## 0.9 Paired scorer

Add `scripts/analysis/paired_speedup.py`:

```
paired_speedup.py <segments.csv> --exp-job NAME --fresh-jobs GLOB [--metric it_delta_net]
```

- Join experienced and fresh rows on ticket.
- Keep pairs where both rewards are 1. Drop rows whose exception is an infrastructure error
  (rate limit, non-zero agent exit) and count them separately.
- Speedup = exp(mean over pairs at position >= 2 of log(fresh / experienced)).
- Interval: bootstrap over sequences when several are given, otherwise over pairs.
- Print one line: speedup, interval, solved experienced, solved fresh, the position-1 placebo,
  and counts of dropped rows.
- `--metric` accepts `it_delta_net` (default), `n_llm_calls`, `agent_seconds`, `sdc_usd`.

## 0.10 Tests and docs

- Add offline tests for: stacked patch application, refusal of rotation designs on a chain,
  paired compile output layout, regression list wiring, hints flag.
- Add a short section "Chain sequences" to `docs/SPEC.md` describing 0.1 to 0.9.

## Done when

- atlas-commerce compiles and checks exactly as before.
- A two-ticket toy chain under `scripts/atlas/testdata/` passes `check`, `validate_chain.py`
  with the oracle and no-op agents, and `compile --design paired` produces three task
  directories.
