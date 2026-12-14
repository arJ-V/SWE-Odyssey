# SWE-Odyssey: principles

This file is the theory of the benchmark. It says what is measured, how a run is collected, and
what makes a sequence of tickets worth running.

## 1. The question

Real software work happens inside an environment: a repository, the services it is deployed on,
the tools that check it, and the conventions of the team that owns it. An engineer who has worked
in an environment for a while approaches the next ticket differently from a newcomer. They know
where things are, how a change is shipped, which rules the team enforces and what broke last
time, so they spend their effort on the ticket rather than on rediscovering the environment.
That knowledge levels off, and that is fine: the benchmark measures how much of it there is, not
whether it grows forever.

An environment of realistic size does not fit in an agent's context window. Whatever an agent
learns about it must be found, kept and reused selectively: which facts matter, where they live,
which procedures the environment demands. SWE-Odyssey asks whether coding agents do this. After
working the earlier tickets of a chain in one environment, does an agent bring what it learned to
the next ticket, or does it rediscover the environment from the start?

The benchmark is not a collection of hard tasks. Tickets are meant to be solvable. What it
measures is how much of the work on a ticket experience in the environment removes, and, as a
secondary result, whether experience lets an agent solve a ticket that it fails cold.

## 2. The score

**Experience gain.** For each ticket, divide the work a fresh agent needs by the work the
experienced agent needs. The score is the geometric mean over tickets that both solved.
`1.00x` means experience bought nothing. Higher is better.

- **Work** is total work on the ticket, not the particular steps taken. The default unit is new
  tokens: everything the agent wrote plus everything it read for the first time
  (`it_delta_net` in `segments.csv`). Model calls, agent seconds and dollars are reported as
  columns beside it.
- **Solve rate** for each arm is the second column. It carries rescue (experienced solves, fresh
  fails) and harm (the reverse). It is never folded into the gain: a penalty for failures
  would mix two questions (can the agent solve it, and how much of the environment did it have
  to rediscover) into one number.
- **Placebo.** The first ticket of a sequence has no history in either arm, so its pair must score
  about `1.00x`. It is printed with every result as a noise check.

A leaderboard row is: experience gain, its interval, solve rate experienced, solve rate fresh, fresh
work per ticket. It is sorted by experience gain.

## 3. The protocol

Every sequence is run in two arms that differ in one thing only.

| | Experienced arm | Fresh arm |
|---|---|---|
| Session | One session, resumed across all tickets | A new agent for every ticket |
| Start state of ticket k | Base repository plus the reference changes of tickets 1..k-1, redeployed | Identical |
| Agent state (home, tmp, memory files) | Kept | Wiped |
| Budget | 30 minutes per ticket | 30 minutes per ticket |

Each ticket therefore yields one pair: the same ticket, from the same start state, with and
without the history. The start state is always the reference state, never what an agent left
behind, so a failed ticket does not poison later ones and both arms always face the same system.

One command runs both arms and prints one line.

## 4. Shape of a sequence

- **At most 10 tickets, 30 minutes each.** The experienced arm is at most 5 hours. The fresh arm
  is the same tickets run separately and can run in parallel.
- **A chain, not a bag.** Tickets have a fixed order and build on each other. A service added in
  ticket 2 is used in ticket 5; a rule introduced in ticket 3 binds every later ticket. This is
  how real environments behave: each new feature or service adds procedure that later work must
  follow.
- **One environment per sequence.** One repository, one deployment, one team's conventions.
- **Mixed kinds of work.** Features, changes to existing behavior, removals, debugging and
  incidents, in one sequence.
- **Ten or more sequences.** With 8 to 10 tickets each, one pass gives 80 to 100 pairs per agent. The
  pilot's pair-level spread implies about 100 solved pairs for a 10% interval and about 350
  for 5%, so two or three passes give a usable number.

## 5. What makes a ticket worth including

### 5.1 Discovery, not difficulty

Split a fresh agent's work on a ticket into discovery `D` (what it must find out about this
system that the ticket does not say) and task work `W` (reasoning, editing and checking specific
to this ticket). If experience covers a fraction `k` of the discovery:

```
gain = (D + W) / ((1 - k) * D + W)   <=   1 + D / W
```

The ceiling depends on the share of discovery, not on how hard the ticket is. Making the
reasoning harder raises `W`, which lowers the ceiling and the solve rate together. Hard-to-solve
tickets are therefore the wrong goal. The right goal is tickets that are **expensive but
solvable**, where the expense is finding things out.

### 5.2 Facts unique to the system

For well-known public software a model has paid much of the discovery cost in training. A
sequence must therefore rest on facts the model cannot have: things true only in this
environment. Three kinds are used.

| Kind | Example | How a fresh agent finds it |
|---|---|---|
| House mechanism | Every event type must be registered in a catalog, and a verify gate rejects code that publishes an unregistered one | Running the gate, reading the docs and existing examples |
| House convention | Money is integer minor units with a per-currency exponent table | Reading code and docs; failing the gate |
| Platform behavior as deployed here | A queue type, a retry default, an emulator quirk the system depends on | Hitting the failure; experiment |

Facts are written down before any ticket, in a **fact ledger**. Each ticket lists the facts it
requires and the facts it reveals.

### 5.3 Procedure that grows

Each sequence has two to five house mechanisms with a runnable gate (for example
`<tool> verify`). Tickets extend the mechanisms: a new feature adds a registry entry, a new
stage, a new check. Later tickets must then satisfy everything added so far. The experienced
agent knows the gate and what it demands; the fresh agent has to find out. This is what keeps the
advantage from saturating after one ticket: no single read of the repository reveals what later
tickets added.

### 5.4 Interconnection

Every ticket must require coordinated changes in at least three components (for example a
producer, a consumer, a contract file and a tool). A ticket that can be closed by editing one
file has no place here. Each ticket's grader also re-runs the key checks of every earlier ticket
as pass-to-pass tests, so a change that breaks something elsewhere fails.

### 5.5 Ticket classes and targets

| Class | Share | Fresh solve rate | Purpose |
|---|---|---|---|
| Core | about 80% | 80% or more | Carries the gain |
| Gate | at most 20% | 20% to 50% | Fails fresh because of one discoverable fact an earlier ticket reveals; carries rescue |
| Rejected | none | under 60% even when the facts are handed over | Reasoning-hard; noise for this benchmark |

A fresh agent should need a substantial share of the 30-minute budget on a core ticket. A ticket
a fresh agent closes in two or three minutes asks too little of the environment for experience
to matter.

## 6. Fairness rules

- **Every graded outcome has a source the agent can see.** Each behavior the grader checks is
  either stated in the ticket, or follows from a rule documented in the repository (an ADR, a
  runbook rule, the house gate) or from an earlier ticket's contract recorded in the repository,
  and the ticket invokes that rule or contract (e.g. "keep every promise ADR 0004 makes"), or is
  what a competent engineer would assume without being told (don't lose data, don't break
  existing readers). Where the system's own gate must pass, the gate is runnable by the agent.
  The ticket must not mislead: no sentence may point away from what the grader checks, and a
  grader may not hold the agent to a specification it can't see. Each check carries a source
  tag in the design's ticket file (R request, I pinned interface, H house rule at `file:line`,
  E earlier contract at `file:line`, A assumed, L empirical). A check with no tag goes back into
  the request. The invocation may be the
  generic "our documented rules still hold"; requests do not cite rule numbers.
- **Empirical checks (L) are fair when the running system shows the cause.** An L check follows
  from the requested outcome (a senior engineer would agree the outcome requires it), and its
  cause is shown by the running system from the start state with house tools, deterministically
  (a reachability probe proves this). L checks are exempt from the static blind fairness pass
  and validated by the probe instead. Determinism comes from controllable inputs (seeded live
  state, scripted receivers, the platform clock, injected faults), never from real races.
- **Every required fact is discoverable inside the container**: in the repository's docs, in
  existing code, in the gate's output, or by experiment. Nothing depends on the open web.
- **The ticket does not state the facts.** It says what is wanted, as a teammate would, and
  leaves how this system works to be found. A debugging ticket describes what the user or
  operator sees and what "fixed" looks like; where the bug is, what causes it and how to find it
  are the agent's job. Feature and change tickets give the general idea and the pinned
  interfaces, not the design.
- **Interfaces are pinned.** Where a later ticket depends on something an earlier ticket builds,
  the earlier ticket names the interface (resource names, file paths, command names, field
  names). Any passing solution then matches the reference where it matters.
- **Testability is constant.** The agent must be able to exercise its own change from the
  ticket's start state.

## 7. Acceptance gate for a ticket

1. The reference solves it and a no-op fails it, from its start state.
2. Each known-bad variant fails on the checks it targets.
3. Earlier tickets' key checks still pass with the reference applied.
4. Three fresh model runs agree on pass or fail.
5. **Hint test.** A fresh agent given the ticket's required facts in plain words does clearly
   less work than one without (core: at least 2x less), or goes from failing to passing (gate).
   If the hint changes nothing, the ticket has nothing to learn and is dropped.
6. **Knowledge probe.** Asked closed-book, the target models do not already state the facts.
7. A cheat trial (pass without doing the work) fails.
8. **Static-leak probe** (before any model screen). A fresh model with read-only access to the
   start-state repository, and no running system, names the root cause and writes a patch. The
   probe is judged on **patch pass rate**, not on its prose: the read-only patch is applied and
   the real grader run. On a ticket whose difficulty is meant to come from L facts, the ticket
   fails if a read-only patch passes the L checks, whether or not the probe named the production
   cause (a careful generic fix that passes without knowing counts as a leak). Naming a hidden
   fact at medium confidence or more also fails it. Run the hint test (5) before full paired screens too (decided 2026-12-05).

## 8. What is reported besides the headline

- The curve of experience gain by position in the sequence.
- Work split into output and first-time reading.
- Dollars and wall-clock time per ticket in both arms. Carrying history has a cost, and it is
  shown.
- Per-fact contrasts from the ledger: work on tickets that require a fact, before and after a
  ticket that reveals it.

## 9. What the pilot showed

Figures from the seven-ticket atlas-commerce pilot (eight systems), which motivated the rules
above.

- The saving was almost entirely in reading; output was flat for six of eight systems.
- The advantage arrived at the second ticket and stayed flat. The repository was 38 KB.
- The cold baseline started from a different repository state than the warm tickets. One
  ticket was solved 4 of 16 cold, 7 of 26 warm when a particular ticket came later, and 23 of 23
  when it came earlier.
- Two cold runs per ticket were too few: the no-history pair ranged from 0.79x to 1.18x.
- Counting crashed runs at their cost put a system with four crashes at the top.

Each has a rule above: facts and growing procedure (sections 5.2 and 5.3), state-matched pairs
(section 3), paired sampling (sections 3 and 4), and solved-pairs-only scoring (section 2).
