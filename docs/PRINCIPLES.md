# SWE-Odyssey: principles

This file is the theory of the benchmark. It says what is measured, how a run is collected, and
what makes a sequence of tickets worth running. Build directions live in `BUILD.md`; each
sequence's design lives in its own `SEQUENCE.md`.

## 1. The question

An engineer who has worked in a system for a while does the next ticket with less effort than a
newcomer would. They already know where things are, how to ship a change, which conventions the
team enforces, and what broke last time. That advantage levels off, and that is fine: the
benchmark measures how large it is, not whether it grows forever.

SWE-Odyssey asks the same of a coding agent: after working earlier tickets in one system, how much
less work does the next ticket take, compared with the same agent meeting that ticket cold?

The benchmark is not a collection of hard tasks. Tickets are meant to be solvable. What it
measures is whether solving them gets cheaper with experience, and, as a secondary result,
whether experience lets an agent solve a ticket that it fails cold.

## 2. The score

**Experience speedup.** For each ticket, divide the work a fresh agent needs by the work the
experienced agent needs. The score is the geometric mean over tickets that both solved.
`1.00x` means experience bought nothing. Higher is better.

- **Work** is total work on the ticket, not the particular steps taken. The default unit is new
  tokens: everything the agent wrote plus everything it read for the first time
  (`it_delta_net` in `segments.csv`). Model calls, agent seconds and dollars are reported as
  columns beside it.
- **Solve rate** for each arm is the second column. It carries rescue (experienced solves, fresh
  fails) and harm (the reverse). It is never folded into the speedup: a penalty for failures
  makes the number stop meaning "faster".
- **Placebo.** The first ticket of a sequence has no history in either arm, so its pair must score
  about `1.00x`. It is printed with every result as a noise check.

A leaderboard row is: speedup, its interval, solve rate experienced, solve rate fresh, fresh
work per ticket. It is sorted by speedup.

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
  how real codebases behave: each new feature or service adds procedure that later work must
  follow.
- **One system per sequence.** One repository, one deployed environment, one team's conventions.
- **Mixed kinds of work.** Features, changes to existing behavior, removals, debugging and
  incidents, in one sequence.
- **Ten sequences.** With 8 to 10 tickets each, one pass gives 80 to 100 pairs per system. The
  pilot's pair-level spread implies about 100 solved pairs for a 10% interval and about 350
  for 5%, so two or three passes give a usable number.

## 5. What makes a ticket worth including

### 5.1 Discovery, not difficulty

Split a fresh agent's work on a ticket into discovery `D` (what it must find out about this
system that the ticket does not say) and task work `W` (reasoning, editing and checking specific
to this ticket). If experience covers a fraction `k` of the discovery:

```
speedup = (D + W) / ((1 - k) * D + W)   <=   1 + D / W
```

The ceiling depends on the share of discovery, not on how hard the ticket is. Making the
reasoning harder raises `W`, which lowers the ceiling and the solve rate together. Hard-to-solve
tickets are therefore the wrong goal. The right goal is tickets that are **expensive but
solvable**, where the expense is finding things out.

### 5.2 Facts unique to the system

For well-known public software a model has paid much of the discovery cost in training. A
sequence must therefore rest on facts the model cannot have: things true only in this
repository. Three kinds are used.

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
| Core | about 80% | 80% or more | Carries the speedup |
| Gate | at most 20% | 20% to 50% | Fails fresh because of one discoverable fact an earlier ticket reveals; carries rescue |
| Rejected | none | under 60% even when the facts are handed over | Reasoning-hard; noise for this benchmark |

A fresh agent should need a substantial share of the 30-minute budget on a core ticket. A ticket
a fresh agent closes in two or three minutes has no room to speed up.

## 6. Fairness rules

- **Every graded outcome is stated.** The ticket states each behavior the grader checks, or
  states that the system's own gate must pass, and the gate is runnable by the agent.
- **Every required fact is discoverable inside the container**: in the repository's docs, in
  existing code, in the gate's output, or by experiment. Nothing depends on the open web.
- **The ticket does not state the facts.** It says what is wanted, as a teammate would, and
  leaves how this system works to be found.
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

## 8. What is reported besides the headline

- The curve of speedup by position in the sequence.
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
