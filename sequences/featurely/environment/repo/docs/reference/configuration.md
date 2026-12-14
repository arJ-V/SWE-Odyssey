# Configuration

Where the store's settings live, what each one does, and what the store keeps outside the
repository. Settings that say what the system is meant to do are files in the repository, reviewed
like code; what the system has done lives under `$FEATURELY_HOME`, in the online store and in the
landing area, never in the repository.

## Environment

| Variable | Default | Read by | Meaning |
|---|---|---|---|
| `FEATURELY_HOME` | `/var/lib/featurely` | the store, featctl | Everything the store keeps on disk (below) |
| `FEATURELY_LANDING` | `$FEATURELY_HOME/landing` | the store, featctl | The landing area (docs/landing.md) |
| `FEATURELY_REDIS_URL` | | the store, featctl | The online store, `redis://user:password@host:port/db` |
| `FEATURELY_REDIS_URL_FILE` | | the store, featctl | A file holding that URL; on workstations `/shared/agent/redis_url`. Used when `FEATURELY_REDIS_URL` is unset |
| `FEATURELY_NOW` | | `featurely.clock` | Pins the house clock to an ISO instant. Sandboxes set it to the moment of the production copy |
| `FEATURELY_PRODUCTION` | `/opt/featurely-production` | featctl (`deploy`'s `production` component) | The frozen production copy a sandbox is restored from, read-only |
| `FEATURELY_TOOLS` | `/opt/featurely-tools` | `bin/featctl` | The featctl release to run |
| `FEATURELY_REPO` | set by `bin/featctl` | featctl | The repository featctl works on. Set for you |
| `FEATURELY_GO`, `FEATURELY_NODE` | | `featctl validate` (H3-vectors) | The Go and Node that run the direct readers' vectors programs, where the release has none beside it (it looks for `/opt/go` and `/opt/node` first, then these, then `PATH`) |
| `TZ` | `America/Chicago` on batch hosts | nothing in the store | The hosts' zone. The store never depends on it (ADR 0002) |

On a workstation, `/etc/profile.d/10-featurely.sh` puts the batch hosts' interpreter
(`/opt/featurely-venv/bin`) first on `PATH` for login shells, so `python3` has the store's pinned
libraries. `bin/featctl` uses that interpreter whether or not it is on `PATH`.

## `featurely.yaml`

The store-wide settings, read by the store (`featurely.config`) and by featctl.

| Setting | Value | Meaning |
|---|---|---|
| `runs.retention_days` | 60 | Daily cutoffs computed and kept per batch version: the offline materializer computes the runs a version lacks in the last 60 cutoffs (ADR 0002) |
| `online.view_expiry` | 7d | Redis expiry of value hashes after their last write. Garbage collection only: it never decides whether a value is current (ADR 0003) |
| `online.counter_expiry` | 9d | The same for counter hashes |
| `parity.sample` | 200 | Entities per version `parity-check` reads without `--sample` (ADR 0006) |
| `stream.poll_seconds` | 5 | Seconds between the consumer's passes when `featctl stream` runs without `--once` |

A change here changes every version at once. Changing `runs.retention_days` changes which runs
exist, and so what training sets and saved datasets can be built from: talk to Growth first.

## Files in the repository

| File | Owner | What it configures |
|---|---|---|
| `registry/features/<name>.yaml` | the feature's owner | A feature and its versions (docs/registry.md) |
| `registry/views.yaml`, `registry/entities.yaml` | feature store | Views, entities and their id kinds |
| `registry/consumers.yaml` | each consumer's owner | Who reads which versions (docs/consumers.md) |
| `registry/registry.lock` | written by `featctl publish` only | Each published version's hash, slot and amendments |
| `registry/key_vectors.yaml` | feature store | Golden vectors of the key encoder and codec, probe ids (ADR 0003, ADR 0013) |
| `deploy/schedule.yaml` | platform | Production jobs ([../runbooks/jobs.md](../runbooks/jobs.md)) |
| `deploy/commands.yaml` | platform, with the plugin's owner | Plugin commands ([entry-points.md](entry-points.md#plugin-commands)) |
| `deploy/monitors.yaml` | platform, with feature owners | Monitoring rules, overrides, silences, routes (ADR 0009) |
| `docs/contracts/<source>.yaml` | the producing team | Landing contracts (ADR 0014) |
| `models/<name>.json`, `models/rules/<name>.yaml` | the model's owner | Models and rule packs (ADR 0011) |
| `models/specs/<name>.yaml` | the model's owner | Input specs: what a model is given and from where |
| `models/jobs.yaml` | the job's owner | Batch scoring jobs |
| `consumers/risk_rules/rules.yaml` | Risk | Order review rules |
| `consumers/care_card/card.yaml` | customer care | The account card's spec, talking points and fields |
| `consumers/ops_board/board.yaml`, `zones.yaml` | dispatch-ops | The board's settings and the zone directory (ADR 0015) |
| `legacy/csv_export/columns.yaml` | feature store | The nightly export's columns (ADR 0008) |
| `requirements.lock` | platform | The batch hosts' pinned libraries |

`.github/CODEOWNERS` names the reviewers per path. The tool's own code is not in the repository: its
release is installed at `/opt/featurely-tools` and belongs to the platform team.

## `$FEATURELY_HOME`

| Path | Written by | Holds |
|---|---|---|
| `offline.duckdb` | the offline materializer, erasure, `dataset save` | The offline store ([../data-dictionary/offline-store.md](../data-dictionary/offline-store.md)) |
| `duckdb/` | DuckDB | DuckDB's home directory (extensions), set by `db.connect` |
| `landing/` | producers, `tools/land_batch.py`; erasure rewrites batch files | The landing area, unless `FEATURELY_LANDING` points elsewhere |
| `labels/` | Growth's label jobs | Label files for training sets |
| `train/` | `build-train-set` (by convention), `dataset save` | Training sets, Parquet or CSV |
| `exports/` | `export-csv` | `customer_features_<yyyymmdd>.csv` (ADR 0008) |
| `scores/<job>/` | `churn_scorer`, scoring jobs | `<yyyymmdd>.jsonl` and, for scoring jobs, `<yyyymmdd>.jsonl.manifest.json` |
| `reports/<consumer>/` | `plan_report`, `care_card` | The consumers' nightly reports |
| `monitor/` | `monitor run --save` | `history.jsonl` and `reports/<yyyymmddTHHMMSSZ>.json` |
| `ops_board/history/` | the ops board service | `<yyyymmdd>.jsonl`, the board's snapshots |
| `erasures/` | `tools/erase_customer.py` | `log.jsonl`, one line per erasure run |

Field-level descriptions of these files are in [../data-dictionary/artifacts.md](../data-dictionary/artifacts.md).

In a sandbox, `bin/featctl deploy --all` deletes all of it and restores the production copy: the
landing area, the offline store, labels, saved training sets and the nightly artifacts. What the
production copy does not hold (a monitor history, the board's snapshots, an erasure log) starts
empty.

## The online store

Redis, one database per environment, reached with the URL above. The store's Redis user may read
and write `fl:` keys and nothing else, and may not run administrative or dangerous commands (`KEYS`,
`FLUSHDB`, `FLUSHALL`, `CONFIG`, ...). The layout is ADR 0003's; where each version lives is its
slot in `registry/registry.lock` (`bin/featctl registry show REF`). The keys under `fl:_sys:` are
the store's bookkeeping, written by the consumer and by featctl; nothing else writes them.
