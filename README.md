# SWE-Odyssey

**Do coding agents learn to work in an environment?**

SWE-Odyssey is a benchmark of long-horizon software work in a single environment. Each sequence is
one deployed system (a repository, the services it runs on, and one team's conventions) and a
chain of eight tickets that build on each other. Over the chain an agent meets far more of the
environment than it can keep in its context window. The question is whether it turns that
experience into knowledge it can use on the next ticket, the way an engineer who has been on a
team for a month works differently from one on their first day.

[Sequences](sequences/) · [Specification](docs/SPEC.md) · [Principles](docs/PRINCIPLES.md)

## News

- **2026-12**: The release dataset: 11 sequences, 88 tickets across data, infrastructure,
  security, ML and product systems. Reference runs for GPT-6.2 Sol (Codex) are done; Claude Opus 5.5
  (Claude Code) runs are under way.

## How it works

Every ticket is solved twice from the same starting state of the environment:

- **fresh**: an agent that has never seen the environment solves the ticket on its own;
- **experienced**: one agent works through the whole chain in order, its session carried from
  each ticket to the next.

A ticket's starting state is the environment with the reference changes of the earlier tickets
applied and deployed, never whatever an agent left behind. The two arms differ only in what the
agent has already seen of the environment.

The score is the **experience gain**: the work a fresh agent spends on a ticket divided by the work
the experienced agent spends on it, taken over tickets both arms solved and combined as a
geometric mean (tickets 2 to 8, with a bootstrap interval). Work is counted as new tokens: what
the model writes, plus context entering its prompt for the first time. A gain of `1.00x` means
the agent carried nothing useful forward. Solve rates are reported beside the gain, not folded
into it, and the first ticket of each chain, where neither arm has history, is a noise check.

A gain above one is not about speed. It measures how much of what the agent needs for a ticket it
already knows, and how much it has to rediscover from the environment.

## Dataset

| Sequence | Environment |
|---|---|
| [`nanolm`](sequences/nanolm) | Data and training pipeline for a small in-house language model |
| [`mediavault`](sequences/mediavault) | Multi-tenant media library on a simulated AWS stack |
| [`streamyard`](sequences/streamyard) | Kafka-style streaming pipelines for a grocery marketplace |
| [`terraplane`](sequences/terraplane) | Terraform-style platform repository on a simulated AWS account |
| [`cdcbridge`](sequences/cdcbridge) | Postgres-to-DuckDB change-data-capture bridge |
| [`ledgerline`](sequences/ledgerline) | Double-entry payments ledger for a marketplace |
| [`featurely`](sequences/featurely) | In-house ML feature store |
| [`workdock`](sequences/workdock) | Multi-tenant team workspace with a command palette and extensions |
| [`duckhouse`](sequences/duckhouse) | dbt analytics warehouse with a finance close |
| [`relaybox`](sequences/relaybox) | Multi-tenant webhook relay |
| [`gatekeep`](sequences/gatekeep) | Rust API gateway with layered access policies |

Each sequence runs locally in Docker, with AWS services emulated on LocalStack where a system uses
them. Ten of the eleven repositories hold 1.0 to 1.5 million characters (nanolm's about 0.3
million, beside its data and model artifacts), and each environment also has deployed state the
repository does not show: databases, queues, logs, live configuration.

```
sequences/<sequence>/
├── sequence.toml          # ticket order, roles, timeouts
├── environment/           # Dockerfile, platform, base repository
└── tickets/<ID>/
    ├── ticket.md          # what the agent is given
    ├── gold.patch         # reference change
    ├── tests/             # hidden grader, run against the live environment
    └── known_bad/         # wrong changes the grader must reject
```

## Getting Started

Install [Harbor](https://docs.harborframework.com) and [uv](https://docs.astral.sh/uv/). Docker
must be running.

```sh
git clone https://github.com/arJ-V/SWE-Odyssey.git && cd SWE-Odyssey
uv tool install harbor==0.22.0
uv sync
```

Check a sequence without a model (the reference change must pass every ticket and an empty
change must fail it):

```sh
uv run python scripts/atlas/validate_chain.py sequences/ledgerline --work build/validate --paired
```

Run both arms with an agent. Model API keys go in the environment Harbor runs in.

```sh
uv run python scripts/atlas/run_paired.py sequences/ledgerline \
    -a claude-code -m anthropic/claude-opus-5-5 --label opus55 --out jobs/ledgerline
```

This writes one row per ticket attempt to `jobs/ledgerline/segments.csv` and prints the
experience gain. To score in another unit, or over several sequences:

```sh
uv run python scripts/analysis/experience_gain.py jobs/*/segments.csv \
    --exp-job 'opus55-*-exp' --fresh-jobs 'opus55-*-fresh-*' --metric n_llm_calls
```

`--metric` is one of `it_delta_net` (new tokens, the default), `n_llm_calls`, `agent_seconds` or
`sdc_usd`.

## Citation

```bibtex
@misc{sweodyssey2026,
  title  = {SWE-Odyssey: Do Coding Agents Learn to Work in an Environment?},
  author = {{SWE-Odyssey authors}},
  year   = {2026},
  url    = {https://github.com/arJ-V/SWE-Odyssey}
}
```

## License

MIT; see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
