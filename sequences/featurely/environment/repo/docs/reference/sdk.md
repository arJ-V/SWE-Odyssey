# The store's Python API

What code in this repository, and the consumers it runs, may call. featurely is not a package anyone
installs: it runs from the repository with the batch hosts' interpreter (`/opt/featurely-venv`,
`requirements.lock`), and featctl puts the repository on the path of every child process it starts
([entry-points.md](entry-points.md)). A script run by hand does the same with
`PYTHONPATH=. /opt/featurely-venv/bin/python3 ...` from the repository root.

The modules below are the supported surface. Anything else (the materializers, the key encoder, the
consumer) is the store's own machinery: call it only through featctl.

Contents: [Serving SDK](#serving-sdk-featurelysdk) ·
[Configuration](#configuration-featurelyconfig) · [Clock](#the-clock-featurelyclock) ·
[Registry](#the-registry-featurelyregistry) · [Missing values](#missing-values-featurelypolicy) ·
[Errors](#errors-featurelyerrors) · [Accounts](#accounts-featurelyentities) ·
[Scoring](#scoring-featurelyscoring) · [Other subsystems](#other-subsystems)

## Serving SDK (`featurely.sdk`)

The read path of every consumer (ADR 0004, docs/consumers.md). It reads the online store and the
registry files of the repository it runs from; it never opens the offline store or the landing area,
so it runs anywhere Redis is reachable.

```python
from featurely import config
from featurely.sdk import FeatureClient

client = FeatureClient(config.load())
values = client.get(["d_0001", "d_0002"], ["customer_sessions_30d@1", "customer_refunds_90d@1"])
# {"d_0001": {"customer_sessions_30d@1": 4, "customer_refunds_90d@1": 0}, "d_0002": {...}}
ids = client.entities("customer_core")
```

### `FeatureClient(cfg=None, *, now=None)`

| Argument | Meaning |
|---|---|
| `cfg` | A `Config` (`featurely.config.load()` when omitted). The client keeps `cfg.redis()`'s connection and loads the registry from `cfg.repo` once, at construction |
| `now` | An aware datetime that replaces the house clock for this client's reads. Tests use it; production code leaves it out |

A client is cheap to keep and not thread-safe: give each thread its own. The registry is read when
the client is made, so a long-running process (the ops board service) picks up a new version only
when it makes a new client.

### `client.get(entity_ids, refs, *, fill=True) -> dict[str, dict[str, object]]`

The values of `refs` for `entity_ids`, as `{entity_id: {ref: value}}`, with one entry per id given
(ids that have nothing stored still get an entry) and one key per ref.

- `refs` are pinned refs, `<name>@<k>`. Each must be a version that is served online: status
  `published` or `deprecated` and `online: true` in its registry entry. Anything else raises
  `UsageError` (`... is not served online`); a ref that does not exist raises `UnknownRef`; a
  string that is not a ref raises `UsageError`.
- Values come back as the Python type of the version's dtype: `int` and `money` as `int`, `float64`
  as `float`, `bool` as `bool`, `string` as `str`. Money is in minor units.
- A batch version's value is read at the version's value slot in the online store (ADR 0001, the
  slot recorded in `registry/registry.lock`) and decoded with the codec (ADR 0003).
- A streaming version's value is its counters, aggregated by the registry entry's `aggregation`
  (`featurely.sdk.AGGREGATIONS`; `sum` is the one there is) as ADR 0007 defines it.
- **Filling.** With `fill=True` (the default) a missing value is replaced by its version's
  missing-value policy (ADR 0004): `zero` gives 0 of the dtype, `constant` the version's
  `fill_value`, `null` gives `None`. When a value counts as missing is ADR 0004's "When is a value
  missing".
- `fill=False` exists for the store's own checks (parity, the monitor's drift sample). Consumers never
  pass it (H4-policy): a consumer that wants to know whether a value was missing is asking a question
  the policy already answered when the version was published.

The reads are pipelined: one round trip per call for all batch refs, one per streaming ref. Ask for
many ids in one call rather than one call per id: the ops board reads all its zones in one call, and
the scoring framework reads a job's whole population in one call.

### `client.entities(view) -> list[str]`

Every entity id with keys in `view` (values or counters), sorted. It walks the view's keys with
`SCAN` (never `KEYS`, which the store's Redis user may not run), so it costs a pass over all of the
view's keys. Unknown views raise `UsageError`.

Use it to find a population (the scoring framework's `population.views`, the ops board's zones with
counters), not to test one id: `get` answers that.

### `client.now() -> datetime`

The client's `now` if one was given, else the house clock.

## Configuration (`featurely.config`)

```python
cfg = config.load()            # reads featurely.yaml and the environment
cfg.home, cfg.landing, cfg.repo
cfg.offline_path               # $FEATURELY_HOME/offline.duckdb
cfg.redis()                    # a redis.Redis client, bytes in and out
```

`load(tool=None, repo=REPO) -> Config`. `tool` is what featctl decided for the call (below); code
that is not an entry point leaves it out.

| Attribute | Value |
|---|---|
| `repo` | The repository root (the directory holding `featurely.yaml`) |
| `home` | `$FEATURELY_HOME`, default `/var/lib/featurely` |
| `landing` | `$FEATURELY_LANDING`, default `<home>/landing` |
| `settings` | `featurely.yaml` as a dict |
| `offline_path`, `duckdb_home`, `exports_dir`, `scores_dir`, `train_dir` | `<home>/offline.duckdb`, `<home>/duckdb`, `<home>/exports`, `<home>/scores`, `<home>/train` |
| `retention_days` | `runs.retention_days` (60) |
| `view_expiry`, `counter_expiry` | `online.view_expiry` (7d), `online.counter_expiry` (9d) as timedeltas |
| `definition_sha(ref)` | The definition hash featctl computed for `ref` for this call, `"unknown"` outside one |
| `refused()` | The refs featctl refused for this call (their definition or slot differs from the lock) |
| `redis_url()` | `$FEATURELY_REDIS_URL`, else the contents of `$FEATURELY_REDIS_URL_FILE`; `RuntimeError` when neither is set |
| `redis()` | One client per `Config`, made on first use; a socket that stays silent for 60 s is an error |

`settings(repo) -> dict` reads `featurely.yaml` alone. Every setting is described in
[configuration.md](configuration.md).

## The clock (`featurely.clock`)

The only source of "now" (ADR 0002, H1-clock). Everything returns or takes aware UTC datetimes unless
it says naive.

| Function | Returns |
|---|---|
| `now()` | `$FEATURELY_NOW` parsed, else the system clock, aware UTC |
| `parse(text)` | An ISO instant with a zone as aware UTC; `ValueError` for a naive one |
| `iso(t)` | `2026-01-07T06:00:00Z`, with milliseconds only when there are some |
| `as_utc(t)` | `t` as aware UTC; a naive `t` is taken to hold UTC already |
| `to_naive_utc(t)` | The naive datetime DuckDB's `TIMESTAMP` columns hold |
| `to_ms(t)`, `from_ms(ms)` | Epoch milliseconds and back |
| `utc_day(ms)` | The UTC day of an instant as `yyyymmdd` |
| `day_start(t)` | 00:00Z of `t`'s UTC day |
| `duration(text)` | `30m`, `48h`, `7d` as a timedelta; `ValueError` otherwise |

`TZ` on the batch hosts is `America/Chicago`. Nothing here reads it, and nothing in the store may.

## The registry (`featurely.registry`)

```python
reg = registry.load()                                   # the repository's registry/
v = reg.version("customer_sessions_30d@1")              # a Version, or UnknownRef
reg.batch(), reg.online_batch(), reg.streaming(), reg.online()
reg.views, reg.entities, reg.consumers                  # the YAML files as dicts
reg.id_kind("customer", "c_001234:2")                   # "member"
registry.parse_ref("customer_sessions_30d@1")           # ("customer_sessions_30d", 1)
```

| `Registry` method | Versions |
|---|---|
| `versions()` | Every version of every feature, any status, sorted by ref |
| `batch()` | Batch versions that get runs: published or deprecated, with a SQL file |
| `online_batch()` | Those of `batch()` with `online: true` |
| `streaming()` | Streaming versions, published or deprecated, online |
| `online()` | Every version served online, batch and streaming |

A `Version` is frozen. Its fields are the registry entry's: `name`, `version`, `entity`, `view`,
`owner`, `status`, `dtype`, `mode`, `window`, `online`, `ttl`, `policy`, `fill_value`, `sql`,
`stream`, `lag`. Derived properties:

| Property | Value |
|---|---|
| `ref` | `<name>@<version>` |
| `column` | `<name>__v<version>`: its run table's name and its training-set column |
| `table` | `snap.<column>` |
| `sql_type` | `BIGINT`, `DOUBLE`, `BOOLEAN` or `VARCHAR` |
| `window_days` | The window in days, `None` for `all` |
| `ttl_delta`, `lag_delta` | timedeltas, `None` for `none` |
| `handler_module` | `featurely.stream.handlers.<name>_v<version>` |
| `inputs`, `aggregation` | A streaming version's `stream` block |
| `served` | Status `published` or `deprecated` |

The registry module reads; it never writes. Publishing and the lock are featctl's (`featctl
publish`, ADR 0001). Lock entries are read with `bin/featctl registry show REF [--json]`.

## Missing values (`featurely.policy`)

The only code that fills (ADR 0004, H4-policy). Consumers do not import it: the SDK has already
filled what they get.

| Function | Use |
|---|---|
| `fill_value(version)` | What a missing value of `version` becomes |
| `fill(version, value)` | `value`, or `fill_value(version)` when it is `None` |
| `typed(dtype, value)` | `value` as the Python type of `dtype` |
| `sql_fill(version, column)` | A SQL expression: `column` filled by the policy (`coalesce(...)`, or the column itself for `null`) |
| `sql_literal(version, value)` | A typed SQL literal of `value` |

`POLICIES` is `("zero", "null", "constant")`. An unknown policy raises `ValueError` naming the ref.

## Errors (`featurely.errors`)

| Class | Exit code featctl gives it | Raised for |
|---|---|---|
| `FeaturelyError` | 1 | A failure the store detected on purpose |
| `UsageError` | 2 | A request it cannot serve: a bad argument, an unknown view, a version not served online |
| `UnknownRef` (a `UsageError`) | 2 | A ref with no registry entry; `.ref` holds it |
| `LandingError` | 1 | The landing area is not what the protocol says (a manifest line that does not parse, ...) |

Any other exception from an entry point is a bug: featctl prints the traceback and exits 1.

## Accounts (`featurely.entities`)

Which account a customer profile is on (ADR 0012). A customer id is a profile; an account is an
owner and the member profiles on its plan.

```python
from featurely import entities

directory = entities.load(cfg)                    # as known at the house clock
directory = entities.load(cfg, at=moment)         # as known at another moment
directory.owner_of("c_001234:2")                  # the owner of the account that profile is on
plans = directory.accounts(profile_ids)           # {owner: [member profiles among profile_ids]}
rows = entities.fold(values, plans, {"customer_sessions_30d@1": "sum",
                                     "customer_avg_basket_30d@1": "owner"})
entities.owner_of("c_001234:2", cfg=cfg)          # one lookup; the directory is loaded once and kept
```

| Call | Returns |
|---|---|
| `load(cfg=None, at=None)` | A `Directory` from the offline store's `stg.accounts`, the changes of batches landed before `at` (default the house clock) that had happened before it. A store without the source gives an empty directory: every profile is on the plan its id names |
| `Directory.owner_of(profile)` | The owner of the account `profile` is on: an owner id, or the profile itself when it is an account of its own |
| `Directory.owner_at(profile, t)` | The same at an earlier moment, by what the directory knows; `None` before the service added the profile |
| `Directory.history(profile)` | The profile's `Membership` periods, oldest first |
| `Directory.members_of(owner, profiles=())` | The member profiles on `owner`'s plan |
| `Directory.accounts(profiles)` | `profiles` grouped by account, `{owner: [members]}`, sorted |
| `Directory.summary()` | Counts for logs: changes, profiles, profiles not on the plan their id names, own accounts, anomalies, ignored changes |
| `fold(values, plans, rules)` | One row per account of `plans`: each ref folded by its rule over the owner's and members' values |
| `check_rules(rules)` | `rules` when every rule is one of `RULES`, else `ValueError` |

Fold rules (`entities.fold.RULES`): `sum` (counts and money; missing adds nothing), `owner` (the
owner's own value: averages, ratios), `max`, `min`, `any` (flags). There is no default rule: the
reader names one per ref. Never fold by cutting an id at its colon: the id names where a member
profile started, the directory says where it is.

`featurely.entities.ids` holds the two things an id says by itself: its kind by the registry's
patterns (`kinds(cfg).kind(id)`, `is_test(id)`) and `minted_owner(profile)`, the owner a member id
was minted for. Code that leaves out test accounts uses `kinds(cfg).is_test`.

The directory reads the offline store read-only, briefly; a reader that runs while the offline job
holds the file gets DuckDB's lock error, which names the holder's PID. The nightly schedule runs the
readers after the offline job.

## Scoring (`featurely.scoring`)

Batch scoring: a model, the input spec that feeds it and a job that writes the night's rows (ADR
0011, [../runbooks/scoring.md](../runbooks/scoring.md)).

```python
from featurely import scoring

spec = scoring.spec.load(cfg.repo, "basket_propensity")    # models/specs/basket_propensity.yaml
frame = scoring.sources.read(cfg, spec, day)               # Frame: rows by id, raw values, counts
model = scoring.models.load(cfg.repo, "basket_propensity_v1")
model.score(frame.rows[some_id])
result = scoring.jobs.run(cfg, "basket-propensity", day)   # writes the job's file and manifest
scoring.jobs.explain(cfg, "basket-propensity", day, some_id)
```

| Module | Main calls |
|---|---|
| `spec` | `load(repo, name)` (parsed and checked against the registry), `parse(data)`, `check(spec, registry)`, `undeclared(spec, consumer, registry)`, `names(repo)`. `InputSpec.refs`, `.names`, `.input(name)`, `.hash`, `.file_for(home, day)` |
| `sources` | `read(cfg, spec, day)` dispatches to `read_sdk` (population from `FeatureClient.entities`, values filled by the SDK, accounts folded with `entities.fold` when `population.accounts`) or `read_csv` (a file a job wrote for the day). `population(client, spec)` |
| `models` | `load(repo, name)` gives a `Logistic`, `Scorecard` or `RulePack`; each has `score`/`decide`, `explain` and `record(row_id, row, id_column)`. `check_inputs(model, spec)`. `path_of(repo, name)`: `churn_v4` is `models/churn_v4.json`, `rules/refund_watch` is `models/rules/refund_watch.yaml` |
| `transforms` | `parse(text)` gives a `Transform` (`.text`, `.apply`); `describe()` lists them. `none`, `dollars`, `cap:N`, `floor:N`, `clip:LO,HI`, `flag`, `log1p`, `bucket:E1,E2,...`, `zscore:MU,SD`, `per_day:N`; `cap_180` is the older spelling of `cap:180` |
| `jobs` | `declared(repo)`, `get(repo, name)`, `resolve(repo, job)` (a `Plan`), `run(cfg, name, day, out=None)` (a `Result`), `explain(cfg, name, day, row_id)`, `read_output(path)`, `manifest_path(path)` |
| `compare` | `diff_files(a, b, tolerance=0.0)` and `diff_records(...)`: a `Diff` with `added`, `removed`, `changed`, `same`, `.clean`, `.largest(n)` |

Errors: `SpecError`, `SourceError`, `ModelError`, `TransformError`, `JobError`, each naming the file,
the row or the input that is wrong. A source never drops a row it cannot transform: it raises.

## Other subsystems

Their modules' docstrings are the reference; the ADRs and runbooks say how to use them.

| Module | Entry calls | Docs |
|---|---|---|
| `featurely.entities.erasure` | `survey(cfg, id)`, `survey_many`, `erase(cfg, id, request)`, `erase_many`: one customer id exactly, refused on an online store of another key format | ADR 0012, [erasure.md](../runbooks/erasure.md) |
| `featurely.datasets` | `ops.save`, `ops.reproduce`, `ops.diff`; `store.get`, `store.all_specs`, `store.content_hash`. Builder rules in `featurely/training/rules.py` are only ever added | ADR 0010, [training-sets.md](../runbooks/training-sets.md) |
| `featurely.monitor` | `engine.run(cfg, at=None, checks=None, refs=None)` gives a `Report` (`measurements`, `alerts`, `errors`); `metrics`, `spec.load`/`problems`, `history.load` | ADR 0009, [monitoring.md](../runbooks/monitoring.md) |
| `featurely.contracts` | `spec.load_all(repo)`, `check.check_event(contract, event)`, `report.report(cfg, ...)`, `report.check_batch(cfg, batch_id)` | ADR 0014, [landing-contracts.md](../runbooks/landing-contracts.md) |
