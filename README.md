# SWE-Odyssey

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)
[![Harbor 0.22](https://img.shields.io/badge/harbor-0.22-blue.svg)](https://docs.harborframework.com/tasks/multi-step)

**How much does a coding agent learn from working in your system?**

[Principles](docs/PRINCIPLES.md) · [Specification](docs/SPEC.md) · [Sequences](sequences/) · [Review rubric](docs/design/QA_RUBRIC.md)

## Overview

We want coding agents with a senior engineer's judgment about design and engineering in general.
But a senior engineer on a team is valuable for a second reason too: they know *this* system. They
know its conventions, its tooling, its quirks, and why it was built the way it was, and that
knowledge makes every next ticket cheaper and safer. Benchmarks measure general skill everywhere.
They almost never measure this second kind, because every task starts cold: each ticket is the
agent's first day.

SWE-Odyssey measures how experienced an agent becomes in one environment. The agent works through
a **chain of tickets in one system**: one repository, one deployed environment, one team's
conventions. Each ticket is solved twice from the same start state:

- **fresh**: an agent new to the system solves the ticket alone;
- **experienced**: one agent solves every ticket in order, its session resumed between tickets.

The start state of every ticket is the repository with the reference changes of the earlier
tickets applied and redeployed, never what an agent left behind. The two arms differ only in the
agent's history, so the difference between them is what experience bought.

The score is the **experience gain**: how much less work the experienced agent needs for the same
ticket. For each ticket both arms solved it is fresh work divided by experienced work; tickets are
combined as a geometric mean over tickets 2 onward. `1.00x` means experience bought nothing. The
first ticket of each chain has no history in either arm and is reported as a noise check. Solve
rates are reported beside the gain, never folded into it.

| Measure | What it counts |
|---|---|
| new work (default) | tokens the model writes plus context entering its prompt for the first time |
| steps | model calls |
| time | wall-clock time the agent spent |
| dollars | every token of the ticket's model calls at list price |

## Dataset

Ten chain sequences of eight tickets, 79 of them scored, in [`sequences/`](sequences/). Each is a
small AWS system on LocalStack with its own house mechanisms (registries, contracts, a `verify`
gate) that later tickets extend. Every ticket has a reference change, a grader that runs against
the live system, and known-wrong variants the grader must reject.

```
sequences/<sequence>/
├── sequence.toml          # ticket order, roles, timeouts
├── environment/           # Dockerfile, platform, base repository
└── tickets/<ID>/
    ├── ticket.md          # what the agent is given
    ├── gold.patch         # reference change
    ├── tests/             # hidden grader
    └── known_bad/         # wrong changes the grader must fail
```

A ticket with `role = "setup"` runs in its chain, because later tickets start from its change, but
is not scored.

## Getting started

Requires Docker, [uv](https://docs.astral.sh/uv/) and [Harbor](https://docs.harborframework.com/tasks/multi-step) 0.22.

```sh
git clone https://github.com/arJ-V/SWE-Odyssey.git && cd SWE-Odyssey
uv tool install harbor==0.22.0
uv sync
```

Check a sequence without a model: the reference must score 1 and doing nothing 0 on every ticket.

```sh
uv run python scripts/atlas/validate_chain.py sequences/ledgerline --work build/validate --paired
```

## Usage

Run both arms on a sequence. Model API keys go in the environment Harbor runs in.

```sh
uv run python scripts/atlas/run_paired.py sequences/ledgerline \
    -a claude-code -m anthropic/<model> --label <system> --out jobs/paired
```

This writes one row per ticket attempt to `jobs/paired/segments.csv` and prints the experience gain. To
score in another unit, or over several sequences:

```sh
uv run python scripts/analysis/paired_speedup.py jobs/paired/segments.csv \
    --exp-job '<system>-*-exp' --fresh-jobs '<system>-*-fresh-*' --metric sdc_usd
```

`--metric` is one of `it_delta_net` (new work), `n_llm_calls`, `agent_seconds`, `sdc_usd`.

## Repository layout

| Path | Contents |
|---|---|
| [`sequences/`](sequences/) | The benchmark: ten chain sequences |
| [`odyssey/`](odyssey/) | Compiler, accounting and analysis (`odyssey` CLI) |
| [`scripts/`](scripts/) | Chain tooling: compile, validate, run both arms, score |
| [`docs/`](docs/) | [Principles](docs/PRINCIPLES.md), [specification](docs/SPEC.md), [sequence designs](docs/design/) |
| [`tests/`](tests/) | Unit tests (`uv run pytest`) |
| [`archive/`](archive/) | The pilot sequence and its results, and earlier drafts; not scored |

## Adding a sequence

Design, build and acceptance steps are in [docs/design/BUILD.md](docs/design/BUILD.md); the
ticket and grader contract is [AUTHORING.md](archive/pilot/atlas-commerce/AUTHORING.md); every
ticket is reviewed against the [rubric](docs/design/QA_RUBRIC.md) before it is scored.

## License

MIT; see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
