# Commands

Everything is run from the repository root as `bin/featctl ...` (the launcher runs the installed
release on this repository, README "The tool"). `bin/featctl --help` lists the built-in commands and,
at the bottom, the plugin commands of `deploy/commands.yaml`; `bin/featctl COMMAND --help` gives a
command's flags.

Exit codes, everywhere: **0** done, **1** a failure or a finding (a refused version, a mismatch, a
check that failed), **2** a request featctl or the store cannot serve (a bad flag, an unknown ref,
source, view or batch).

## Built-in commands (the platform team's)

### Deploying

| Command | What |
|---|---|
| `deploy --all` | Every component in order: `production`, `offline`, `online`, `stream` (docs/architecture.md "Deploy") |
| `deploy --component NAME` | One component; repeatable, run in the order above whatever order they are given. `landing` is the old name of `production` |

Deploy prints each component's lines (`[production] ...`, `[offline] ...`, `[online] ...`,
`[stream] ...`) and a `REFUSE H2-published <ref>: ...` line for every published version that differs
from its lock entry. It exits 1 when it refused anything, after doing everything else.

`production` deletes `$FEATURELY_HOME` and the online store's `fl:` keys before it restores the
production copy. Anything you made under `$FEATURELY_HOME` by hand (a training set, a scratch score
file, a monitor history) goes with it. Copy it out first.

### The registry

| Command | What |
|---|---|
| `registry list` | Every version: status, mode, view, dtype, online, policy, and its lock state |
| `registry show REF [--json]` | One version: its registry entry, its definition hash, its lock entry and slot. `--json` is the catalog document the direct readers ship (ADR 0013) |
| `registry consumers [--json]` | `registry/consumers.yaml`: each consumer, its owner and the refs it reads |
| `publish REF` | Lock a version: write its entry in `registry/registry.lock` (hash, slot, time). Exits 1 if it is already published |
| `publish REF --amend "REASON"` | Record an amendment of a published version: a fix that keeps its meaning, or a moved slot (ADR 0001). Exits 1 when nothing differs from the lock |
| `validate [--rule ID]... [--json]` | The house rules over the repository (ADRs 0001-0004, 0013). Prints `FAIL <rule>  <where>: <what>` per finding and exits 1 if there is any |

`validate` runs the release's pinned Go and Node for H3-vectors (`/opt/go`, `/opt/node` on
workstations and batch hosts). Outside them, point `FEATURELY_GO` and `FEATURELY_NODE` at Go 1.24 and
Node 22.18 or later.

### Computing and serving

| Command | What |
|---|---|
| `materialize --offline [--ref REF]... [--cutoff ISO]` | Ingest what has landed and compute the runs each published batch version lacks in the retention window, up to `--cutoff` (default: the house clock). Job `offline-nightly` |
| `materialize --online [--ref REF]...` | Load the run in force of each online batch version into the online store. Jobs `online-daily`, `online-late` |
| `materialize` | Both, offline first |
| `stream --once` | Apply what has landed to the streaming counters, then exit |
| `stream` | The same every `stream.poll_seconds` (5 s) until interrupted. Job `stream` |
| `stream --rebuild REF` | Recompute one streaming version's counters (ADR 0007) |
| `build-train-set --labels CSV --refs REF[,REF...] --out PATH [--format parquet\|csv]` | A training set ([../runbooks/training-sets.md](../runbooks/training-sets.md)) |
| `parity-check [--at ISO] [--sample N] [--ref REF]...` | Serving against training (ADR 0006). Exits 1 on a `MISMATCH`. Job `parity-nightly` |

`materialize` and `stream` refuse a version whose definition or slot differs from its lock entry, as
deploy does, and exit 1 after doing the rest. Both check the online store's key format first and
stop with a message naming the deploy to run when it is not the code's: only deploy's `online`
component migrates (ADR 0003).

### Looking

| Command | What |
|---|---|
| `inspect ENTITY [--view V] [--raw]` | What the online store holds for one entity, decoded (or the raw bytes) |
| `landing ls [--source S]` | One line per manifest line: source, line, seq, batch id, landed at, events, and whether it has landed by the house clock |
| `landing show BATCH_ID` | A batch's manifest lines and its events |
| `query "SQL" [--json]` | A read-only query of the offline store through the house connection (UTC, the store's DuckDB home). `--json` prints `{"columns", "rows"}` |
| `schedule list [--json]` | The production jobs of `deploy/schedule.yaml` |
| `run CONSUMER [ARGS...]` | A consumer's `main(ARGS)` (below) |

`query` opens the store read-only, so it works while nothing holds it read-write, and fails with
DuckDB's lock error (which names the holder's PID) while the offline job or an erasure runs. Prefer it
to opening the file yourself: it sets the session zone and DuckDB's home for you.

## Plugin commands (the store's, `deploy/commands.yaml`)

| Command | Subcommands | Docs |
|---|---|---|
| `contracts` | `report [--source S]... [--since ISO] [--until ISO] [--json]`, `check BATCH_ID [--json]`, `show SOURCE` | ADR 0014, [landing-contracts.md](../runbooks/landing-contracts.md) |
| `dataset` | `save NAME --labels CSV --refs REF[,REF...] --owner TEAM [--note TEXT] [--format F]`, `list [--json]`, `show NAME [--json]`, `reproduce NAME [--out PATH] [--json]`, `diff NAME NAME` | ADR 0010, [training-sets.md](../runbooks/training-sets.md) |
| `score` | `list`, `show JOB [--date D]`, `run JOB --date D [--out FILE]`, `explain JOB --date D --id ID`, `diff A B [--tolerance T]`, `check`, `transforms` (most take `--json`) | ADR 0011, [scoring.md](../runbooks/scoring.md) |
| `monitor` | `run [--at ISO] [--check C]... [--ref R]... [--json] [--notes] [--save] [--fail-on SEVERITY]`, `online [--ref R]... [--at ISO] [--examples N]`, `drift REF [--dataset NAME] [--at ISO]`, `rules [--ref R] [--json]`, `metrics`, `history [...]`, `last [--json]` | ADR 0009, [monitoring.md](../runbooks/monitoring.md) |
| `export-csv` | `--date YYYY-MM-DD` | ADR 0008 (being retired), [csv-export.md](../runbooks/csv-export.md) |

Their exit codes follow the house's, with these specifics:

- `contracts report` exits 0 with or without violations (it is a report); `contracts check` exits 1
  when the batch has a violation, so a producer's CI can call it.
- `dataset reproduce` exits 1 when the rebuilt set does not have the saved content or cannot be
  rebuilt (a label file gone or changed).
- `score diff` exits 1 when the two files differ beyond the tolerance; `score check` exits 1 on any
  problem with a job, spec or model.
- `monitor run` exits 0 whatever it found, 1 with `--fail-on SEVERITY` when an unsilenced alert of
  that severity or worse fired, 3 when a check could not run; `monitor rules` exits 1 when
  `deploy/monitors.yaml` does not fit the registry.

## Consumers (`bin/featctl run ...`)

| Command | What |
|---|---|
| `run churn_scorer --date D` | Growth's nightly churn scores to `scores/churn/<yyyymmdd>.jsonl` |
| `run plan_report --date D` | Customer care's family-plan refund report to `reports/plan_report/<yyyymmdd>.csv` |
| `run care_card --date D [--account ID] [--calls]` | Customer care's account cards to `reports/care_card/<yyyymmdd>.jsonl`; `--account` prints one card, `--calls` the accounts to call |
| `run risk_rules --order JSON` | Risk's review decision for one order, as one JSON line |
| `run ops_board [--json]` | The zone board: one line per zone, or `{"at", "ref", "zones"}` |
| `run ops_board board\|zones\|zone Z\|desks\|check\|page\|snapshot\|history\|serve ...` | The board's richer views, the directory, the HTTP service (ADR 0015, [ops-board.md](../runbooks/ops-board.md)) |

`D` is a UTC day, `YYYY-MM-DD`. Paths are under `$FEATURELY_HOME`.

## Operator scripts (`tools/`)

Run with the batch hosts' interpreter from the repository root: `python3 tools/<script> ...`. They
read `$FEATURELY_HOME`, `$FEATURELY_LANDING` and the online store of the environment, like the jobs.

| Script | What |
|---|---|
| `land_batch.py --source S FILE [--batch-id ID] [--landed-at ISO] [--seq N]` | Land a batch by hand, as a producer does (docs/landing.md) |
| `gen_labels.py --week YYYY-Www --count N --out PATH [--seed S]` | A label file in Growth's format |
| `erase_customer.py ID --request PRIV-N` (and `--dry-run`, `--verify`, `--batch FILE`, `--log`, `--store S`, `--json`) | Erasure ([erasure.md](../runbooks/erasure.md)) |
| `redis_top.py` | Keys and fields per kind and view, and the largest hash (SCAN only) |
| `zone_directory.py table\|diff\|lending` | The ops board's zone directory as a table, a diff of two versions, the lending groups |
| `sync_exports.py --to DIR [--days N]` | Copy the nightly exports to Analytics' share (job off) |
| `backfill_v0.py` | The pre-registry backfill, kept for old notebooks; do not use for anything new |

## Production jobs

`deploy/schedule.yaml`, printed by `bin/featctl schedule list [--json]`: each job's time (UTC), the
command it runs, the job it waits for (`after`) and its owner. `{date}` is the run's UTC day and
`{yesterday}` the day before. How a night fits together and how to rerun one:
[../runbooks/jobs.md](../runbooks/jobs.md).
