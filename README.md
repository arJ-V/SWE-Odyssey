# SWE-Odyssey

Do coding agents learn on the job?

## Why

A model's weights are fixed, but an agent that keeps working in one system accumulates
experience of it: where things live, how they are deployed, which conventions the team enforces,
what broke last time. A human engineer turns that experience into speed. An engineer who has
worked in a system for a week needs less effort for the next ticket than one who arrived this
morning. That advantage levels off, and that is fine: the benchmark measures how large it is,
not whether it grows forever.

Coding benchmarks mostly miss this. They hand an agent one ticket from a clean start and
score pass or fail, so every ticket is the agent's first day. SWE-Odyssey measures the
continual-learning question directly: **after working earlier tickets in one system, how much
less work does the next ticket take than the same agent would need meeting it fresh?**

It is not a collection of hard tasks. Tickets are meant to be solvable. What is measured is
whether solving them gets cheaper with experience and, as a second result, whether experience
lets an agent solve a ticket it fails without it. The reasoning behind the design is in
[docs/PRINCIPLES.md](docs/PRINCIPLES.md).

## What it measures

An agent works through a **chain of tickets in one system**: one repository, one deployed
environment, one team's conventions. The tickets have a fixed order and build on each other,
as work in a real codebase does. Each ticket is measured twice, from the same start state:

- **fresh**: a new agent with no history solves the ticket alone;
- **experienced**: one agent solves every ticket in order, with its session resumed between
  tickets, so everything it saw and did earlier is available to it.

The start state of a ticket is always the repository with the reference changes of the earlier
tickets merged and redeployed, never what an agent left behind. So the two arms differ in one
thing only, the agent's history, and a failed ticket does not poison the ones after it.

The result is the **experience speedup**: for each ticket, the work the fresh agent needed
divided by the work the experienced agent needed, combined as a geometric mean over the tickets
both solved. `1.00x` means experience bought nothing; higher is better.

| Measure | What it counts |
|---|---|
| solved | hidden tests pass; reported per arm beside the speedup, never folded into it |
| new work | new tokens in the ticket: what the model wrote plus context that entered its prompt for the first time (the default unit of work) |
| steps | model calls the agent made on the ticket |
| time | wall-clock time the agent spent on the ticket |
| dollars | every token of the ticket's model calls at list price |

The first ticket of a chain has no history in either arm, so its pair must come out near
`1.00x`. It is printed with every result as a noise check and kept out of the score.

## The sequences

Ten chain sequences of eight tickets each, 30 minutes per ticket. Each is a small AWS system on a
local emulator with its own house mechanisms (registries, contracts, a `verify` gate the system
enforces) that later tickets extend, so that what an agent has to find out is true only in that
repository. The work is mixed: features, changes to existing behaviour, removals, debugging and
incidents.

| Sequence | System | Checked |
|---|---|---|
| [`ledgerline`](sequences/ledgerline/) | Payments ledger with refunds, settlement and reconciliation | yes |
| [`parcelgrid`](sequences/parcelgrid/) | Parcel tracking on a stream, a single-table store and rebuildable projections | yes |
| [`mediavault`](sequences/mediavault/) | Media asset pipeline with renditions, dedupe, quotas and deletion | yes |
| [`fleetpulse`](sequences/fleetpulse/) | Device telemetry with aggregation, alerting and an archive | yes |
| [`tenantforge`](sequences/tenantforge/) | Multi-tenant control plane with provisioning, suspension, offboarding and cell moves | yes |
| [`newsdesk`](sequences/newsdesk/) | Publishing pipeline with rendering, search, newsletters, embargoes and takedowns | yes |
| [`shipyard`](sequences/shipyard/) | Internal deploy platform with canaries, rollback, locks and drift repair | yes |
| [`claimsflow`](sequences/claimsflow/) | Insurance claims workflow with human review, payouts and recovery | yes |
| [`marketfeed`](sequences/marketfeed/) | Catalog pricing with imports, scheduled prices, promotions and a price cache | yes |
| [`auditlake`](sequences/auditlake/) | Audit log lake with a hash chain, tokenized personal data, retention and erasure | yes |

Every ticket has a reference change, a grader that runs against the live system, and known-wrong
variants the grader must reject. "Checked" means, without any model: through Harbor, the
reference scores 1 and doing nothing scores 0 on every ticket of the chain, and the reference
scores 1 on every fresh task; on the development stack, every known-wrong variant scores 0 on the
checks it targets. All ten are through that, and every ticket was also read against a written
rubric ([design/QA_RUBRIC.md](design/QA_RUBRIC.md)) by a reviewer that had not built it; the
tickets it flagged were fixed and checked again. One ticket, `AL-02`, is kept in its chain because
the tickets after it start from its change, but is not scored (`role = "setup"`): review found too
little in it to discover. That leaves 79 scored tickets.

The pilot sequence, [`atlas-commerce`](sequences/atlas-commerce/), is one small e-commerce backend
with seven independent tickets (deploying infrastructure, writing code, repairing a production
fault, tightening an access policy). Its tickets can run in any order, so it was measured with
rotated orderings instead of a chain.

## First run on the chains

One system so far, Codex with GPT-6.2 Sol, one run of each arm on all ten sequences (62 ticket
pairs solved by both arms, from the second ticket on). No run hit an API rate limit: fresh tickets
ran one agent at a time and each experienced session ran alone.

| Measure | Experience speedup | 95% interval |
|---|---|---|
| new work | 1.29x | 1.19x to 1.41x |
| steps (model calls) | 1.35x | 1.21x to 1.48x |
| time | 0.98x | 0.88x to 1.10x |
| dollars | 0.90x | 0.84x to 0.96x |

It solved 76 of 79 scored tickets with experience and 73 of 79 fresh. The first ticket of each
chain, the noise check, came out at 0.98x. With experience it needed less new work and fewer
steps, but it was not faster and cost more: every call of a long session carries the whole
session.

## How systems line up so far

![Warm ÷ cold per ticket for every system run on the pilot sequence](docs/results-fcc9cbf0.svg)

These are the pilot's results. Each row is one system (a model inside its vendor's agent) on
`atlas-commerce`. Every ticket was run without history ("cold") twice and with history ("warm")
in five to nine rotated orderings, and the chart shows warm ÷ cold per ticket: the inverse of the
speedup, so below 1 means experience helped.

The pilot is why the protocol above looks the way it does. The saving was almost entirely in
reading and arrived at the second ticket; the cold runs started from a different repository
state than the warm ones; two cold runs per ticket were too few; and counting failed runs at
their cost rewarded crashing. The chain sequences, the state-matched pairs and the
solved-pairs-only score answer those findings one by one
([docs/PRINCIPLES.md](docs/PRINCIPLES.md), section 9).

## Run it

Needs Docker, [Harbor](https://docs.harborframework.com/tasks/multi-step) 0.22 and
[uv](https://docs.astral.sh/uv/). Model API keys go in the environment Harbor runs in.

A chain sequence, both arms, one line out:

```sh
# Check the setup without a model: the reference scores 1 and doing nothing 0 on every ticket.
uv run python scripts/atlas/validate_chain.py sequences/ledgerline --work build/validate --paired

# Experienced arm (the whole chain, one resumed session) and fresh arm (each ticket alone,
# from the same start state), then one row per ticket attempt and the experience speedup.
uv run python scripts/atlas/run_paired.py sequences/ledgerline -a claude-code -m anthropic/<model> \
    --label <system> --out jobs/paired

# The same score in another unit, or over more sequences and passes already in jobs/paired.
uv run python scripts/analysis/paired_speedup.py jobs/paired/segments.csv \
    --exp-job '<system>-*-exp' --fresh-jobs '<system>-*-fresh-*' --metric sdc_usd
```

The pilot sequence, with rotated orderings:

```sh
# Compile: 14 rotated orderings of the tickets, and one cold task per ticket.
uv run python scripts/atlas/compile_atlas.py compile sequences/atlas-commerce --out build/atlas/williams --design williams
uv run python scripts/atlas/compile_atlas.py compile sequences/atlas-commerce --out build/atlas/cold --design cold

# Check the setup with the reference agent: every step should score 1.
harbor run -p build/atlas/williams/<one ordering> -a oracle -o jobs/atlas --job-name oracle -n 1 -y

# Cold: each ticket alone. Warm: every ordering in turn, session resumed between tickets.
harbor run -p build/atlas/cold -a claude-code -m anthropic/<model> -o jobs/atlas --job-name cold1 -n 1 -y
harbor run -p build/atlas/williams -a claude-code -m anthropic/<model> --resume-trajectory -o jobs/atlas --job-name warm -n 1 -y

# After each job: remove the trial's leftover containers.
python3 scripts/atlas/cleanup_job.py jobs/atlas/<job name>

# One row per ticket attempt, then the warm ÷ cold ratios.
uv run python -m odyssey.cli account jobs/atlas --out jobs/atlas/segments.csv
uv run python -m odyssey.cli analyze jobs/atlas/segments.csv                     # new work
uv run python -m odyssey.cli analyze jobs/atlas/segments.csv --metric sdc_usd    # dollars
```

How a sequence is built and checked is in [docs/SPEC.md](docs/SPEC.md) (section 12 for chains)
and [sequences/atlas-commerce/AUTHORING.md](sequences/atlas-commerce/AUTHORING.md).

## Licence

MIT; see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
