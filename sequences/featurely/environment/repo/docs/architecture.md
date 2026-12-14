# featurely: architecture

featurely is the feature store of the ML teams: Growth (churn and retention models), Risk (order
review rules) and dispatch's ops board. It turns the event batches the order, refund, session and
support services drop into a landing area into feature values, offline (history, for training) and
online (the latest values, for serving).

```
 upstream services                     featurely                                   readers
 ---------------------   ------------------------------------------------   -------------------
 orders, refunds,        landing area  ->  offline store (DuckDB)            training sets
 sessions, support  -->  (manifests,       raw -> stg -> known_* -> runs  -->  (build-train-set)
 drop batches            batch files)            |                          parity-check
                              |                  v                               
                              |           online serializer --> Redis <-- serving SDK <-- consumers
                              +-------->  streaming consumer --> (counters)  Risk's order service
                                                                               (at the locked slots)
```

## Components

| Component | Code | What it does |
|---|---|---|
| Landing area | `featurely/landing.py` | `$FEATURELY_LANDING/<source>/manifest.jsonl` and `batches/<batch_id>.jsonl`. The only input. [landing.md](landing.md), ADR 0005 |
| Offline store | `featurely/offline/` | DuckDB at `$FEATURELY_HOME/offline.duckdb`: `raw.events`, `raw.batches`, the staging views `stg.*` (`staging.sql`), one run table `snap.<name>__v<k>` per batch version and `meta.runs`. Opened only through `db.connect()` |
| Offline materializer | `featurely/offline/materialize.py`, `ingest.py`, `known.py`, `runs.py` | Ingests landed batches by batch id; computes one run per UTC day for every published batch version (ADR 0002) |
| Feature registry | `registry/` | Feature definitions, views, entities, consumers, the lock, the key vectors. [registry.md](registry.md), ADR 0001 |
| Online serializer | `featurely/online/` | Writes the run in force of every online batch version into Redis through the key encoder (`keys.py`) and the codec (`codec.py`). ADR 0003 |
| Streaming consumer | `featurely/stream/` | Keeps short-window counters current between nightly runs: one handler module per streaming version. ADR 0007 |
| Serving SDK | `featurely/sdk.py` | `FeatureClient.get()` and `.entities()`: the read path of every consumer. Reads Redis and the registry, never the offline store |
| Training sets | `featurely/training/` | `featctl build-train-set`. [runbooks/training-sets.md](runbooks/training-sets.md) |
| Parity | `featurely/parity.py` | `featctl parity-check`: serving against training. ADR 0006 |
| Consumers | `consumers/` | `churn_scorer`, `risk_rules`, `ops_board`, `plan_report`. [consumers.md](consumers.md) |
| Legacy | `legacy/csv_export/`, `featurely/legacy/`, `tools/backfill_v0.py` | The nightly CSV export (ADR 0008) and code from before the registry |

Where the store keeps its state, outside the repository: `$FEATURELY_HOME` (default
`/var/lib/featurely`) holds `offline.duckdb`, `landing/`, `labels/`, `exports/`, `scores/`,
`reports/`, `train/` and `duckdb/`, DuckDB's home. Redis comes from `FEATURELY_REDIS_URL`, or from the file
`FEATURELY_REDIS_URL_FILE` names. The clock is `featurely.clock` (ADR 0002).

## Around the core

The components above compute and serve features. These subsystems check what lands, watch what is
served, and turn served values into the teams' nightly outputs. Each reads the core through its
contracts (the serving rule, the slots, the SDK, the landing protocol) and writes nothing a feature is
computed from.

| Subsystem | Code | What it does |
|---|---|---|
| Landing contracts | `featurely/contracts/`, `docs/contracts/` | Each producer's promise about its events; `featctl contracts report` checks landed batches against it, nightly (ADR 0014) |
| Entities and erasure | `featurely/entities/`, `tools/erase_customer.py` | The accounts directory from the `accounts` source: which account a profile is on (`owner_of`, `fold`); erasure of one customer from every store (ADR 0012) |
| Saved datasets | `featurely/datasets/`, `featurely/training/rules.py` | The specs of the training sets models were trained on, in `meta.datasets`, and their reproduction (ADR 0010) |
| Scoring | `featurely/scoring/`, `models/` | Input specs, transforms, models and rule packs, batch scoring jobs with manifests; `featctl score` (ADR 0011) |
| Monitoring | `featurely/monitor/`, `deploy/monitors.yaml` | Every online version measured against what the store promises its readers: freshness, the slots, the consumer, nulls, drift, parity; alert rules (ADR 0009) |
| Direct readers | `clients/go/featread`, `clients/ts/featread` | Ports of the key encoder and codec for the readers that do not run Python: Risk's order service and the board's web page. H3-vectors keeps the three in step (ADR 0013) |
| The ops board service | `consumers/ops_board/` | Dispatch's board over `zone_orders_today@1`: the zone directory, an HTTP API and page, the board's own history (ADR 0015) |

They add to `$FEATURELY_HOME`: `monitor/` (the monitor's saved runs), `ops_board/history/` (the
board's snapshots), `erasures/` (the erasure log) and `reports/care_card/`. The full list is
[reference/configuration.md](reference/configuration.md); the Python API of all of the above is
[reference/sdk.md](reference/sdk.md), and every field they read or write is in the
[data dictionary](data-dictionary/README.md).

## The tool and the store

featctl is the platform team's tool (`.github/CODEOWNERS`, ADR 0001). The tool is the platform
team's release, installed at `/opt/featurely-tools` on every workstation and batch host (its
`featctl` and `gate` packages), and the handler API `featurely/stream/api.py`, which ships in the
repository; `bin/featctl` runs the installed release on the repository it sits in. The rest of the
repository is the store. Feature work changes the store and ships it with the standard
deploy; it never changes the tool, which the platform team releases on its own (the copy that runs
in production is the platform release, not a branch's).

The tool runs as `python -I` with only its own packages importable, and never imports the store.
It runs each of the store's entry points in a child process (the release's `featctl/child.py`): the child puts
the repository on its path, builds the store's configuration with `featurely.config.load()` and
calls the entry point; its return value comes back to the tool as JSON. The tool takes every
decision itself: which runs to restate, which streaming versions to rebuild, which versions to
refuse, whether to migrate the key format, and the gate's verdicts. It hashes definitions from the
files, and reads Redis and the offline store with its own clients. Values only the store's code can
compute (slots, the encoder's outputs, codec tags, the SQL contract) come from a child.

The entry points are part of the house contract:

```
featurely.offline.materialize.run_offline(cfg, refs=None, cutoff=None)
featurely.online.materialize.run_online(cfg, refs=None)
featurely.stream.consumer.run_once(cfg)            featurely.stream.rebuild.rebuild(cfg, ref)
featurely.training.build.build(cfg, labels_path, refs, out_path, fmt)
featurely.parity.check(cfg, at, sample, refs) -> Report
featurely.sdk.FeatureClient(cfg).get(entity_ids, refs, fill=True), .entities(view)
featurely.online.keys: online_key(view, entity_id, version=1), bucket_key(view, entity_id, version=1),
                       state_key(name, *parts), decode_key(key), slot(ref_spec), KEY_FORMAT
consumers/<name>/main.py: main(argv) -> int        plugin commands: <module>:<function>(argv) -> int
```

`cfg.tool` carries what the tool decided for the call: the definition hash of every published
version (`cfg.definition_sha(ref)`, recorded with each run) and the versions it refused
(`cfg.refused()`, which the materializers and the consumer leave alone).

## Deploy

`bin/featctl deploy --all` (or `--component NAME`, repeatable) converges the store to the
repository. Components run in this order:

1. **production** (also called `landing`): delete `$FEATURELY_HOME` entirely and every `fl:` key of
   the online store, then restore the production copy (`$FEATURELY_PRODUCTION`, on workstations
   `/opt/featurely-production`, read-only): the landing area, the offline store with its runs, the
   label drops and nightly artifacts, and what the online store held, consumer positions and build
   records included. The components after it upgrade that copy to the repository, as a release
   does in production.
2. **offline**: ingest what has landed, refresh the staging views, compute the runs each published
   batch version lacks in the retention window; restate every run whose recorded definition hash
   differs from the version's current one.
3. **online**: if the store's key format (`fl:_sys:key_format`) differs from the code's
   (`keys.KEY_FORMAT`), unlink every `fl:` key but that one and start the store afresh; then load
   the run in force of every online batch version.
4. **stream**: apply every landed batch the consumer has not applied; rebuild every streaming
   version that is new or whose definition or slot changed since its counters were last built
   (`fl:_sys:built:<ref>`). After a key-format migration that is every version, from the start of
   the landing area.

A published version whose definition or slot differs from its entry in `registry/registry.lock` is
refused: deploy prints `REFUSE H2-published <ref>: ...`, leaves its runs, values and counters as
they are, the consumer skips its handler, and deploy exits 1 when it is done with the rest.
Nothing else is restated or rebuilt.

## The house rules

`bin/featctl validate` checks the repository against the house rules (the release's gate): H1 time
(ADR 0002), H2 registry, publishing and slots (ADR 0001), H3 the online layout (ADR 0003), H4
missing values (ADR 0004). `bin/featctl parity-check` checks the running store (ADR 0006).
