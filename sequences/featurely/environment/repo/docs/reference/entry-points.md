# Entry points

featctl, the platform team's tool, never imports the store (ADR 0001, docs/architecture.md). Every
time it needs the store to do something it runs one of the store's entry points in a child process.
This page lists them, says what each is given and what it gives back, and states the contracts for
the code the tool runs on a team's behalf: consumers, plugin commands, streaming handlers and feature
SQL.

## How the tool runs the store

```
python -I -B /opt/featurely-tools/featctl/child.py <repo> <request.json> <result.json>
```

The child is the tool's own file, from its release, run with the batch hosts' interpreter
(`/opt/featurely-venv/bin/python3` when it exists). It:

1. puts the repository (`FEATURELY_REPO`, which `bin/featctl` sets to the repository it sits in) at
   the front of its path;
2. builds the store's configuration, `featurely.config.load(tool=<decisions>)`;
3. imports the entry point named in the request (`package.module:function`) and calls it;
4. writes the return value to `result.json` as JSON (datetimes as ISO strings) and exits 0.

An exception that is a `featurely.errors.FeaturelyError` exits with its `exit_code` (1, or 2 for a
`UsageError`) and its message on stderr; any other exception prints its traceback and exits 1. The
tool turns a non-zero exit into its own: `deploy` stops at a failing component, a command exits with
the child's code.

`-I` means the child ignores `PYTHONPATH` and the user's site directory: an entry point gets the
repository and the interpreter's pinned libraries, nothing else. Code that works in a shell with a
custom `PYTHONPATH` and fails under featctl is importing something the batch hosts do not have.

### What `cfg.tool` carries

The tool takes every decision about what to compute and what to leave alone, and passes them in:

| Key | Read with | Meaning |
|---|---|---|
| `definitions` | `cfg.definition_sha(ref)` | The definition hash of every version, computed by the tool from the files (registry entry, SQL, handler module). Recorded with each run the store computes, as `meta.runs.definition_sha` |
| `refused` | `cfg.refused()` | Versions refused for this call because their definition or slot differs from their lock entry (`REFUSE H2-published ...`). The materializers skip them, the consumer skips their handlers |

An entry point never recomputes these and never second-guesses them: a version the tool refused is
left exactly as it is, values and counters included.

## The store's entry points

| Entry point | Called by | Returns |
|---|---|---|
| `featurely.offline.materialize:run_offline(cfg, refs=None, cutoff=None)` | `materialize --offline [--ref R] [--cutoff ISO]`, deploy's `offline` component, job `offline-nightly` | `{"ingested": {source: batches}, "runs": {ref: runs computed}, "seconds"}` |
| `featurely.online.materialize:run_online(cfg, refs=None)` | `materialize --online [--ref R]`, deploy's `online` component, jobs `online-daily` and `online-late` | `{"written": ..., "seconds"}` |
| `featurely.stream.consumer:run_once(cfg)` | `stream`, `stream --once`, deploy's `stream` component, job `stream` | `{"applied", "skipped", "seconds"}` |
| `featurely.stream.rebuild:rebuild(cfg, ref)` | `stream --rebuild REF`, deploy's `stream` component | `{"ref", "batches", "seconds"}` |
| `featurely.training.build:build(cfg, labels_path, refs, out_path, fmt)` | `build-train-set` | a summary of the set written |
| `featurely.parity:check(cfg, at, sample, refs)` | `parity-check`, job `parity-nightly` | a `Report`: `at`, `refs`, `checked`, `mismatched`, `lines` |
| `featurely.online.inspect:inspect(cfg, entity_id, view=None, raw=False)` | `inspect ENTITY [--view V] [--raw]` | lines of text |
| `featurely.landing:ls(cfg, source=None)` | `landing ls [--source S]` | lines of text |
| `featurely.landing:show(cfg, batch_id)` | `landing show BATCH_ID` | lines of text |
| `consumers.<name>.main:main(argv)` | `run <name> [args...]` | the exit code |
| `<plugin entry>(argv)` | `<plugin> [args...]` (`deploy/commands.yaml`) | the exit code |

Arguments are what the command line gave, with `refs` a list of refs or `None` for "every version
it applies to", and instants as ISO strings (`clock.parse` reads them). `parity-check`'s exit code is
1 when `mismatched` is above 0.

Lines an entry point prints start with its component in brackets (`[offline]`, `[online]`,
`[stream]`, `[train]`), so a deploy's output reads as one log. They are for people; nothing parses
them. What scripts read is the return value or a command's `--json`.

The tool also runs a few tasks of its own in the child (named `tool:...`) for values only the store's
code can compute: each version's slot (`featurely.online.keys.slot`), the encoder's answers to the
golden vectors, codec tags and the SQL contract the gate checks. They are the platform team's and
not listed here.

### The entry points' rules

What featctl may assume of every entry point (the gate checks most of them, `bin/featctl validate`):

- **Now comes from `featurely.clock`** (H1-clock). The tool sets `FEATURELY_NOW` in sandboxes and
  for `--cutoff`/`--at` runs; an entry point that reads the system clock computes the wrong day.
- **DuckDB is opened through `featurely.offline.db.connect`** (H1-connect), read-only unless the entry
  point writes. One process at a time may hold the offline store read-write.
- **Keys and hash fields come from `featurely/online/keys.py`** (H3-key-path), values through
  `featurely/online/codec.py`.
- **Only `featurely.policy` fills** (H4-policy).
- **Idempotent.** Running an entry point twice with the same inputs leaves the store as running it
  once. Deploy and the jobs are rerun after any failure, and the on-call runbook's first answer to
  most questions is "run it again".
- **No interaction.** Entry points never prompt and never read stdin.

## Consumers

A consumer is a directory `consumers/<name>/` with `main.py` defining `main(argv: list[str]) -> int`.
`bin/featctl run <name> ARGS...` calls it with `ARGS` (everything after the name, unparsed). It:

- reads feature values through `featurely.sdk.FeatureClient`, filled (H4-policy), or through the
  scoring framework, which does the same;
- names feature versions only as literal refs declared for it in `registry/consumers.yaml`
  (H2-consumer-refs), in its code and in its rule and config files;
- writes under `$FEATURELY_HOME` (`scores/`, `reports/` or a directory of its own) and never writes
  to the online or offline store;
- returns 0 on success, 1 when it could not do its job (a missing input file, a store it cannot
  read), 2 for bad arguments (argparse's own exit code).

The consumers that exist, and who owns each, are in [../consumers.md](../consumers.md).

## Plugin commands

A command that belongs to the system rather than to the tool is a plugin, registered in
`deploy/commands.yaml`:

```yaml
commands:
  dataset:
    entry: featurely/datasets/cli.py:main       # <file in the repository>:<function>(argv) -> int
    help: saved datasets - save, list, show, reproduce, diff (ADR 0010)
```

- The name is lowercase letters, digits and dashes, and may not be a built-in command's
  (`bin/featctl --help` lists them). An entry that takes a built-in name is ignored with a warning.
- `entry` is a path relative to the repository root and a function. The function gets `argv` (the
  arguments after the command's name) and returns the exit code.
- A plugin runs in a child process like every entry point, under the same rules.
- `help` is the one line `bin/featctl --help` shows. Put the ADR in it.

Today's plugins are listed in [commands.md](commands.md#plugin-commands-the-stores-deploycommandsyaml).

## Streaming handlers and feature SQL

The two kinds of definition the store runs on a feature owner's behalf:

- A **streaming handler**, `featurely/stream/handlers/<name>_v<k>.py`, imports only
  `featurely.stream.api` (the platform team's), declares the landing `SOURCES` it reads and
  `handle(event) -> list[api.Increment]`, built with `api.increment(entity, day, input_name, delta)`;
  `api.utc_day(ms)` and `api.is_test(customer_id)` are the helpers. `handle` is a pure function of one
  event: no state, no I/O, no clock (ADR 0007).
- A **batch version's SQL**, `features/<name>/v<k>.sql`, takes `$as_of` (a naive UTC `TIMESTAMP`),
  reads the `known_*` relations only, bounds windows half-open, never fills, and returns exactly
  `(entity_id VARCHAR, value <the dtype's SQL type>)` ([../runbooks/new-feature.md](../runbooks/new-feature.md),
  columns in [../data-dictionary/offline-store.md](../data-dictionary/offline-store.md)).

Both are part of the version's definition hash: changing a published one is an amendment (ADR 0001).
