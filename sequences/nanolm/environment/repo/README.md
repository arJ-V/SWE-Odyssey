# nanolm

The code behind assist, our internal assistant: tokenizer versions, data prep and mixtures,
pretraining and SFT of small GPT models on CPU, per-domain evals, an artifact registry, release
jobs and the governance around them (licences, scrubbing, takedowns, retention).

* **Start here:** [docs/architecture.md](docs/architecture.md), then the ADRs in [docs/adr/](docs/adr/).
* **The house tool:** `bin/lmctl` (`lmctl --help`). `lmctl verify` runs the gate; `lmctl deploy`
  ships a release.
* **Production** is the registry (Postgres, database `nanolm`) and the store (lmstore, bucket
  `nanolm`). Your shell already has an identity for both (`/shared/agent/`). Production changes only
  through release jobs (`deploy/jobs/`, ADR 0009).
* **Tests:** `python -m pytest -q tests` (unit tests need no registry; tests marked `registry`
  need one).

Everything runs on one CPU thread and is deterministic (ADR 0008): the same command gives the same
bytes.

| Directory | What |
|---|---|
| `nanolm/tok/` | byte-level BPE, tokenizer versions, special tokens |
| `nanolm/data/` | source adapters, prep stages, shard formats, loaders, the mixture sampler |
| `nanolm/model/` | the GPT |
| `nanolm/train/` | trainer, checkpoints, resume, provenance, recipes |
| `nanolm/sft/` | chat templates and SFT label masks |
| `nanolm/eval/` | frozen eval sets, the suite, results, the report, the promotion gate |
| `nanolm/registry/` | the registry and store clients, artifacts, lineage, jobs, retention |
| `nanolm/govern/` | licences, the scrubber, takedowns, model cards |
| `nanolm/serve/` | generation for the serving slots (`bin/nl-serve`) |
| `nanolm/jobs/ops/` | the ops release jobs may run |
| `nanolm/cli/` | `lmctl` |
| `registry/migrations/` | registry schema |
| `data/mixture.yaml` | the data catalog |
| `tok/specials.yaml` | the special-token registry |
| `ckpt/schema.yaml` | what a checkpoint holds |
| `recipes/` | training recipes |
| `deploy/jobs/` | release jobs |
