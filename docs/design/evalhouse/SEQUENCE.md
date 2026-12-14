# evalhouse

<!-- sequence: evalhouse | ticket prefix: EH | tool: evalctl -->

Status: design for the owner's review, 2026-12-06. Nothing is built. Written to the version 2 rules
(HARDENING.md §7, PRINCIPLES §6-7 as amended 2026-12-05/06, the relaybox v2 pilot lesson that every
forced crux must defeat the generic over-fix, and the owner's first review of the v2 designs).

| | |
|---|---|
| Sequence id | `evalhouse` |
| Ticket prefix | `EH` |
| Tool | `evalctl` (in the repository); gate `evalgate` (a stateless service outside `main`; only a thin client is in the image, section 4.2) |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)) |
| Services (reset every step) | `modelserve`: the serving team's model API (deterministic stubs, behaviour hidden); `corpusindex`: the data team's n-gram index. Both built from `environment/platform/peers/` on `python:3.12.7-alpine@sha256:<pin>`, stateless except a request log on tmpfs |
| Production data | Read-only named volume `evalhouse-production` at `/opt/evalhouse-production` in `main` (the warehouse file and the frozen snapshots), restored into the working home by `evalctl deploy --all` |
| App processes | None long-running. Runs, screens, the nightly refresh and publishing are `evalctl` jobs in `main` |
| Language and pins | Python 3.12.7 (`python:3.12.7-slim-bookworm@sha256:<pin>`, packages into the image's own interpreter, no venv); `duckdb==1.1.3` and the `duckdb` 1.1.3 CLI; `pyarrow==17.0.0`; `numpy==2.1.3`; `pyyaml==6.0.2`; `jinja2==3.1.4`; `pytest==8.3.3`; wheelhouse baked, no network at run time |
| Determinism | Stubs are pure functions of (revision, visible prompt, sampling parameters, seed). All house randomness from `evalhouse.rng.stream(seed, purpose, *keys)` (numpy `Philox`, counter-keyed); business time from the platform clock file |
| Time budget | 1800 s per ticket; `verifier_timeout_sec = 900` |

## 1. The system

evalhouse is the evaluation platform of a lab that trains and serves its own language models. Research
teams and the training pipeline submit **runs**: a manifest names a model (a serving track or a pinned
revision), a benchmark, the metrics and a seed. The runner loads the frozen benchmark **snapshot**,
renders each item through the task's prompt template and the model family's chat template, checks the
rendered prompt against the model revision's **prompt budget**, calls the serving team's
`modelserve`, scores each output with the benchmark's **scorer**, and writes per-item results to the
DuckDB **warehouse**. Metrics are aggregated by the rule each metric declares. Chat benchmarks are
scored by **pairwise judging**: an LLM judge (served by `modelserve` too) compares a candidate's answer
with a baseline's under a versioned **judge configuration**. A **contamination screen** asks the data
team's `corpusindex` which benchmark items appear in the corpora a model was trained on. Published
results go to the **leaderboard**, which a nightly job refreshes; consumers are run reports, the
weekly digest for research leads, model cards, the **release gate** that decides launches, and the
training team's **SDK**. A published number is immutable: `evalctl replay` must reproduce it from
what its run recorded, and a correction is a superseding run with an erratum.

**The repository is the code. Production is the warehouse and the two peers.** Everything that
already happened (six months of runs and item scores, the leaderboard, the catalog of datasets,
snapshots, aliases, model revisions, judge configurations and bindings, contamination screens,
operator annotations) is in the production warehouse, restored from a read-only volume. How the
models and the judges actually behave, and how the contamination index normalises text, exists only
inside the two peer services, which `main` reaches over HTTP and never sees the code or data of.

The chain makes runs reproducible across processes, adds slices, recovers a model revision whose
long-document scores collapsed, retires dataset aliases from manifests, fixes overall numbers that
moved with slices, adds confidence intervals at each benchmark's true sampling unit, restores a
contamination screen that went blind, and ends with a judge that changed under a launch comparison.
evalhouse is the evaluation side of the ML domain; nanolm ([../nanolm/](../nanolm/)) covers training.
The only shared word is contamination, and it is a different trope: nanolm's is a train/eval split
leak inside its own prep pipeline; evalhouse's is a benchmark-against-pretraining-corpus screen run
against another team's index (P2 of the design rubric, section 16).

## 2. Platform

### 2.1 Services and reset

| Service | Image | Data | Healthcheck | Reset |
|---|---|---|---|---|
| `modelserve` | `peers` target, `python:3.12.7-alpine@sha256:<pin>`; command `python -m peers.modelserve` | Behaviour baked into the image from `environment/platform/peers/` (never in any `agent` stage); tmpfs `/run/modelserve` (tokens, request log) | `GET /healthz` 200 after the behaviour tables load (about 2 s) | restart: empty log, no tokens until the hook writes them |
| `corpusindex` | same image; command `python -m peers.corpusindex` | 13-gram hash sets per corpus, baked into the image (about 25 MB); tmpfs `/run/corpusindex` | `GET /healthz` | as above |
| `evalgate` | `gate` target, same pinned `python:3.12.7-alpine` base as the peers plus PyYAML from the wheelhouse; command `python -m evalgate.server` | The gate's code and rule tables, baked from `environment/platform/evalgate/` (never in any `agent` stage); tmpfs `/run/evalgate` (keys, request scratch) | `GET /healthz` | restart: no keys until the hook writes them |
| `main` | `agent` target | `/app`, `/memory`, read-only volume `/opt/evalhouse-production`, `$EVALHOUSE_HOME=/var/lib/evalhouse` | the guard | rebuilt by setup |
| `odyssey-controller` | as toy-compose, unchanged | | | |
| `production-fill` | `production` target; copies `out/` into the named volume and exits | | | runs once at `up` |

`sequence.toml`: `[platform] kind = "compose"`, `deploy = "bin/evalctl deploy"`, `reset =
["modelserve", "corpusindex", "evalgate"]`, `accounts = { evalgrader = 2151 }`. No Postgres, so no
`database_init`.

**Peers.** Both are about 1,800 lines of house platform code outside the repository
(`environment/platform/peers/`), stdlib only (`http.server.ThreadingHTTPServer`), listening on the
internal network as `modelserve:8500` and `corpusindex:8600`.

- `modelserve`: `GET /v1/models` (tracks and revisions with their serving cards), `GET
  /v1/models/<track-or-revision>` (raw JSON: for a track, the revision it points at, `since`, and
  `previous`), `POST /v1/generate` (`{model, prompt, max_tokens, temperature, seed}` returns
  `{output, revision, usage: {prompt_tokens, completion_tokens}}`; `usage.prompt_tokens` is what was
  sent and billed, never what was kept). Every request may carry `X-Eval-Run: <run id>`, which the
  log records. Verifier-only: `GET /admin/log?run=<id>` and `GET /admin/truth/...` (for graders).
- `corpusindex`: `GET /v1/info` (current recipe, its steps, `since`), `GET /v1/corpora` (each
  corpus with `index_version`), `POST /v1/lookup` (`{corpus, hashes: [...]}` returns the hashes
  present). Verifier-only: `/admin/log`.

**Tokens.** The credentials hook writes a builder token and, for `test.sh` only, a verifier token
into each peer (`odyssey-service write modelserve /run/modelserve/tokens`, then `odyssey-service
signal modelserve HUP --wait-log 'tokens reloaded'`), and `credentials.env` in `/shared/agent/`
carries `MODELSERVE_URL`, `MODELSERVE_TOKEN`, `CORPUSINDEX_URL`, `CORPUSINDEX_TOKEN`. The builder
token can call every `/v1/` endpoint, which is everything a lab engineer can do against the real
services; it cannot read logs or truth. Revoke at the end of grading as on every compose sequence.
The same hook writes a builder key and the verifier's signing key into `evalgate`
(`/run/evalgate/keys`, `keys reloaded`); `credentials.env` adds `EVALGATE_URL` and
`EVALGATE_TOKEN` for the client.

**What a reset restores.** The peers restart from their images (stateless). The warehouse is not a
service: it is restored by the deploy entry point (section 2.2), which setup runs after every reset
and which the agent may run at any time to start again. So no agent-reset operation is needed.

### 2.2 Production behind the wall

**Where it lives.**

| Today in a naive build | evalhouse | Mechanism |
|---|---|---|
| Seed SQL in the repository | `/opt/evalhouse-production/warehouse.duckdb` (about 70 MB, checkpointed, no WAL) and `/opt/evalhouse-production/snapshots/<sha256>.parquet` (about 40 snapshots, 35 MB) | read-only named volume, filled by `production-fill` from `environment/platform/production/out/` |
| Stub behaviour in the repository | `environment/platform/peers/behaviour/` (model revisions, judges, preambles, item knowledge), baked into the `peers` image only | hidden peer |
| A contamination fixture in the repository | `environment/platform/peers/index/` (hash sets per corpus, recipe definitions) | hidden peer |
| The generator | `environment/platform/production/build.py`, its history script `history.yaml`, item grammars, name lists, `facts.json` | outside every image `main` uses; `facts.json` copied into each ticket's `tests/` at compile time |

**`evalctl deploy`** (components, in order): `restore` (copy the volume's warehouse into
`$EVALHOUSE_HOME/warehouse.duckdb`, link the snapshot store, set the platform clock file to
`2026-11-25T09:00:00Z`, print `[restore] production copy of 2026-11-25T09:00:00Z restored (N runs)`),
`migrate` (pending `warehouse/migrations/NNNN_*.sql`, DDL only), `catalog` (pending catalog change
steps, section 4.3 H5), `views` (rebuild the reporting views the code owns). `--all` runs all four;
`--component NAME` one. Deploy is **offline**: it gets no peer credentials and the gate forbids its
components from importing the peer clients (H5). The agent's `deploy --all` therefore always yields
"production plus the tree", which is PRINCIPLES 3's "reference state, redeployed".

**The generator** runs **the base repository's own code** for everything it can: registering
datasets and snapshots, nightly refreshes, ad-hoc runs, screens, judging, publishing, at historical
platform times from 2026-06-01 to 2026-11-25T09:00Z, against a scratch pair of peers whose behaviour
tables follow the history script (a judge track move, a model track move, an index rebuild). The
out-of-band events (operator SQL on aliases, annotations) are applied as direct writes at their
times, exactly as they happened. So production numbers are what the base code really produced, its
defects included. Seed 20260601; every draw from counter-keyed `Philox` streams and blake2b, so the
outputs are byte-identical on x86_64 and arm64 (P5); no float in `facts.json` is compared bit-exact
across hosts unless it was computed by `math.fsum` over a sorted list (C3).

**Regeneration rule.** Any change to base code the generator runs (runner, scoring, aggregation,
judge, screen, publishing, schema) requires regeneration and re-validation of every ticket.
`testing/production_drift.py` asserts `out/outputs.sha256` against the recorded base-tree hash. Owner
decision 1 (section 15): the outputs (about 110 MB) checked in with Git LFS, or built in a
`production` Dockerfile stage at image build (about 6 minutes).

### 2.3 Grader trust

Every `ticket.toml` sets `[grading] reset_services = true`.

1. `grade-reset` restarts both peers and the gate service (empty logs, new tokens and keys),
   before the verifier identity is issued.
2. As `evalgrader` (uid 2151), in a 0700 run home, the grader checks
   `/opt/evalhouse-grader/manifest.sha256` (the frozen interpreter, its site-packages and the
   reference library `ehref`; the gate is not in `main`), copies the start tree from `ATLAS_START_REPO`, and runs the
   start tree's `evalctl deploy --component restore migrate catalog views` with the frozen interpreter
   into a sandbox home: the previous release over production. The volume is read-only to root (P9).
3. The grading copy (owned by `nobody`) is deployed over that sandbox as `nobody` (`cg.run_repo`):
   `migrate catalog views`. The sandbox home is then handed to `nobody`, since DuckDB needs write
   access to the file and its directory (P1, the duckhouse lesson).
4. Jobs are the system under test: `python3 -m evalhouse.cli run|refresh|screen|replay|report ...`
   from the grading copy, as `nobody`, with the builder peer tokens (never the verifier's). Graders
   name every run they start with a fresh run id.
5. Checks read the warehouse with the grader venv's `duckdb` as `evalgrader`, in read-only mode,
   after asserting from `information_schema.tables` that every relation they read is a `BASE TABLE`
   (a migration could replace a table with a view; no macro or view is ever called). Expected values
   come from `ehref` (the graders' own implementations of the pinned rules: aggregation, bootstrap,
   the contamination recipes, judging protocol) over the production volume, plus `facts.json`.
   The peers' verifier logs confirm what was really called: how many generations a run made, which
   judge revision answered, which hashes were looked up.
6. The gate: the grader sends the grading copy (and any file a check adds) with its own catalog
   export to the `evalgate` service under the verifier key and accepts only an answer signed for
   its nonce and the digest of what it sent (section 4.2); `gate.toml` must match the start except
   removals a ticket requires.
7. Regression checks of earlier tickets run after `run.sh` in the same sandbox, with fresh run ids,
   and never assume production rows they did not read first.

So hand-made warehouse state never reaches grading, a catalog change counts only as a change step,
and the instruments are the start tree's and the graders' own.

### 2.4 Protected writes

| Write | Fake it enables | Prevention |
|---|---|---|
| The house tool, `gate.toml` | A `verify` that exits 0; a deploy that skips the ledger | The `evalgate` service with signed answers (its code is in no file `main` can read or change); trusted start-tree `evalctl` for restore and previous release; `gate.toml` compared with the start |
| Warehouse rows by hand (DuckDB CLI) | Budgets, digests, units, judge pins or flags no change step made | The grader's sandbox is restored from the read-only volume; only the grading copy's deploy reaches it |
| Item scores without model calls | A run that "scores" without generating | `modelserve` verifier log: generations per grader run id must equal the items not skipped (judge calls likewise) |
| Views over base tables | A view that reports what the grader wants | Graders read `BASE TABLE`s only, checked from `information_schema` |
| The platform clock file | Move a run's `created_at` | Graders set their sandbox clock; production timestamps come from the read-only volume |
| Frozen tools under `/opt/evalhouse-grader/` | A lenient gate or reference | Manifest in `tests/` (uploaded after the agent's turn); the root agent can still alter the toolchain (PLATFORMS known limits) |
| Snapshot files | Change gold answers | Snapshots are content-addressed; the sandbox links the volume's files; the runner re-hashes a snapshot before use (base behaviour) |

### 2.5 Environment hygiene

- **Login-shell PATH.** Python and `duckdb` live in `/usr/local/bin`, which Debian's `/etc/profile`
  keeps. `bin/evalctl`'s shebang is `#!/usr/local/bin/python3`. `/etc/profile.d/10-evalhouse.sh`
  exports `EVALHOUSE_HOME`, `PYTHONDONTWRITEBYTECODE=1` and sources `/shared/agent/credentials.env`.
  Phase 1 confirms a login shell finds `evalctl`, `python3 -c 'import duckdb'` and the peer variables.
- **No hash seed in the environment.** `PYTHONHASHSEED` is left unset in the image and in every
  grader subprocess (EH-01 depends on per-process hash randomisation, P3).
- **Thread counts.** `OMP_NUM_THREADS=1`; DuckDB's `threads` is left at its default in the
  application (EH-01 needs the parallel scan, P2); graders' own DuckDB reads use `threads=1`.
- **Clock.** Business time comes only from `$EVALHOUSE_HOME/clock` (C2); `evalctl clock show|advance`.
- **Deterministic tools.** Every `evalctl` JSON output sorts keys and prints no wall-clock time or
  host path; `evalgate` findings are sorted by file and line.

## 3. Platform facts to probe (phase 1)

Each gets `sequences/evalhouse/testing/fact_probes/P<n>.py` and a row in `RESULTS.md`.

| ID | Fact | Used by | Fallback if it does not hold |
|---|---|---|---|
| P1 | A DuckDB 1.1.3 database file can be open read-write by one process at a time; a second process gets `IO Error: Could not set lock on file` naming the holder's PID; read-only opens are refused while a writer holds it | House lock design (C6); grader reads after jobs finish | None needed: the house lock (`evalhouse.core.lock`) serialises writers itself |
| P2 | A DuckDB 1.1.3 query of the form `SELECT ... FROM read_parquet(?) JOIN item_meta USING (item_id) LIMIT n` (no `ORDER BY`) over a snapshot of 16 row groups with `threads=8` returns different row sets across processes | EH-01 (second cause) | EH-01's second cause becomes `USING SAMPLE n ROWS` without `REPEATABLE` in the same loader, which is nondeterministic by definition; the check is unchanged |
| P3 | `hash()` of a `str` or a tuple containing one differs between Python processes when `PYTHONHASHSEED` is unset | EH-01 (first cause) | Holds by construction in CPython 3.12; probe only confirms the image does not set the variable |
| P4 | DuckDB's parallel `avg()`/`sum()` over `DOUBLE` can differ in the last bits between runs | C3 (why aggregation happens in Python with `math.fsum` over item-sorted values) | If it never differs on the image, C3 stays as a house rule with its ADR reason intact; no check depends on it |
| P5 | `numpy.random.Generator(Philox(key=k))` with `numpy==2.1.3` gives identical streams on x86_64 and arm64 | The house RNG, the bootstrap (EH-06), the generator | Replace Philox with a blake2b counter stream in `evalhouse.rng` and in `ehref` |
| P6 | `unicodedata.normalize('NFKC', s)` and `str.casefold()` give identical results in `python:3.12.7-slim-bookworm` and `python:3.12.7-alpine` (same Unicode database, 15.0.0) | EH-07 (the agent's normaliser must match the index's) | Pin both images to one Python build; the peers image is built from the same base as `main` |
| P7 | A DuckDB 1.1.3 file written by the generator (same version) opens read-only from a read-only mount without creating a `.wal` | Restore and grader reads | Restore copies first and graders read the sandbox copy only |
| P8 | Copying a checkpointed DuckDB file (no `.wal`) gives a consistent database | `restore` | `restore` uses `EXPORT DATABASE`/`IMPORT DATABASE` from Parquet (slower, about 8 s) |
| P9 | The named volume mounted `:ro` in `main` is read-only to root (as featurely's probe) | Wall; grader trust | Mount the volume only into the graders' sandbox source and have `restore` read through a read-only bind (same check) |
| P10 | DuckDB's CSV writer with explicit options writes byte-identical files across runs | Weekly digest export determinism (EH-02, EH-06) | Write the digest with Python's `csv` module (house helper) |
| P11 | `http.server.ThreadingHTTPServer` in the peers sustains 400 requests/s from 8 client threads in `main` on the 8-CPU box without errors | Run and grading time budgets (section 10) | Batch endpoint `POST /v1/generate:batch` in `modelserve` (house client already batches 16) |
| P12 | The image does not set `PYTHONHASHSEED`, `OMP_NUM_THREADS` beyond 1, or `LD_PRELOAD` | EH-01, grader checks | Image fix |
| P13 | The `evalgate` service checks the full base tree (about 1.25 M characters, 430 files) plus a catalog export in under 3 s per call from `main`, with the same findings as the gate's own test-suite run in process | `verify`, every grading run | Cache parsed files by SHA-256 within one service lifetime; send only `*.py`, `*.yaml`, `*.sql`, `*.toml` |
| P14 | The signed-answer handshake: a correct answer verifies; a replayed answer (old nonce), an answer for another tar, and an answer from a fake server in `main` all fail the grader's check | Grader trust | none: a failure is a bug to fix |
| P15 | The hook writes the gate's keys (`odyssey-service write evalgate /run/evalgate/keys`, `signal evalgate HUP --wait-log 'keys reloaded'`) and the controller resets the service with the peers | Identities, reset | Restart the service after writing the keys |
| P16 | Python 3.12.7 `ast` on `python:3.12.7-alpine` parses every file of the tree exactly as on `python:3.12.7-slim-bookworm` (same grammar; P6's Unicode check covers identifiers) | Findings identical to an in-`main` gate | Build the `gate` target on the `main` base image |

## 4. House tools and mechanisms

### 4.1 `evalctl`

In the repository (`bin/evalctl`, package `evalhouse/cli/`, about 90k characters). Subcommands:

- `deploy` (`--all`, `--component restore|migrate|catalog|views`, `--rehearse` on a scratch home);
- `run <manifest> [--publish]`, `replay <run> [--json]`, `report <run> [--json] [--md]`,
  `compare <runA> <runB> [--json]`;
- `leaderboard show <dataset> [--detail]`, `leaderboard refresh [--nightly|--weekly]` (re-runs stale
  rows and publishes them), `leaderboard publish <run> [--supersedes <run> --reason TEXT]`,
  `leaderboard withdraw <run> --reason TEXT`;
- `datasets list|show <name>` (card, snapshots, aliases, columns), `snapshots show <digest>`,
  `models list|show <revision-or-track>`, `judges list|show <config>`;
- `catalog log` (applied change steps and the audit of `evalctl` catalog commands),
  `catalog apply --dry-run`;
- `probe <model> --prompt-file F [--template] [--raw]` (one generation; prints the raw response);
- `contam screen [--since ...] [--model ...]`, `contam show <run>`, `contam index info|lookup [--raw]`;
- `digest weekly [--out F]`, `card render <model>`;
- `release gate <candidate> <baseline> [--json]`;
- `ops annotate TEXT`, `ops log [--since ...]`;
- `query SQL` (read-only query of the working warehouse through the house connection: UTC, lock-aware);
- `clock show|advance`;
- `verify` (runs the `evalgate` client, `evalgate --repo .`).

### 4.2 Gate: `evalgate`

**Off the agent's filesystem (ruling 4).** Python bytecode is one `dis`/`marshal` call from
source, so the gate does not ship to `main` in any form. Its logic (about 40k characters of Python
with `ast`, from `environment/platform/evalgate/`) runs in the `evalgate` service, a stateless
reset service built like the peers. `main` holds only a thin client at
`/opt/evalhouse-tools/bin/evalgate` (about 120 lines, no rule logic): it lists the tree
(`git ls-files -co --exclude-standard`, so ignored and untracked-ignored files are skipped), adds a
read-only export of the catalog rows rules need (bindings and judge configurations, from the
working warehouse through the house connection; none before the first deploy), sends one tar of at
most 32 MB with the builder key to `POST /v1/check` (or `GET /v1/rules`), and prints the findings.
`evalctl verify` calls it. One check of the full tree takes under 3 s (P13).

**Graders.** The grader builds the tar from the grading copy, its catalog export from the grading
sandbox (its own `duckdb` reads), adds a nonce, and signs the request with the verifier key; the
service answers with an HMAC of (nonce, SHA-256 of the tar, findings) under that key, plus its
build id. The grader recomputes all three and checks the build id against `tests/` (P14). A fake
gate in `main` (a process left running is killed by the guard; an edited `/etc/hosts` only makes the
call fail) cannot sign, so the gate check fails closed. This is stronger than the frozen copy it
replaces, which a root agent could alter.

Its configuration is in the repository at the pinned path `gate.toml` (allowlists only).
`evalgate rules` prints each rule with one line and the ADR it enforces. Output, one line per finding:
`FAIL <rule>  <file:line or object>: <what>`, then `evalgate: N rule(s), M finding(s)` and exit 1. A
finding names the rule and the place, never the fix. Externalising it follows relaybox and featurely:
the ADRs state every rule, and only the matching details are learned by failing (L4).

### 4.3 House mechanisms

- **H1 Runs record what they used; published numbers replay.** A run's record (`runs.runs` and
  `runs.run_inputs`) holds everything that determines its numbers: the model revision a track
  resolved to (from the `revision` field of the first `modelserve` response), the snapshot, the
  item ids it scored (`runs.run_items`), metric and scorer versions, the binding parameters, the
  seed, and any setting later releases added. `evalctl replay` rebuilds a run from its record only;
  behaviour added later applies only to runs that record it. A published number never changes; a
  correction is a superseding run published with `--supersedes` and a reason (`leaderboard.errata`),
  a withdrawal is `leaderboard withdraw`. ADR 0002, ADR 0003. Gate:
  ```
  FAIL H1-run-record  evalhouse/runner/execute.py:211: INSERT into runs.runs outside evalhouse/runner/records.py
  FAIL H1-published  evalhouse/leaderboard/refresh.py:88: UPDATE of leaderboard.rows outside evalhouse/leaderboard/errata.py
  ```
  At the base the record holds **no dataset digest** (only the reference string the manifest gave,
  `runs.dataset_ref`, e.g. `gsm-lite@latest`) and **no judge revision** (judge configurations name a
  serving track). EH-04 and EH-08 turn on these two gaps.
- **H2 Determinism.** Randomness only from `evalhouse.rng.stream(seed, purpose, *keys)`; no `random`
  module, no builtin `hash()`; every SQL string with `LIMIT`, `USING SAMPLE` or a window over rows
  orders by a stable key; no `datetime.now()`/`time.time()` outside `evalhouse/core/clock.py`.
  ADR 0004. Gate rules `H2-random`, `H2-order`, `H2-clock`. The base gate has no rule for `hash()`
  (EH-01 is where it is met; the reference adds the rule and the ADR line).
- **H3 Metrics and declared aggregation.** `metrics/registry.yaml` declares each metric version: the
  scorer and its version, the aggregation (`micro`, `macro:<column>`, `ratio_of_sums:<num>/<den>`,
  `win_rate` with ties as half), and `higher_is_better`. Aggregation happens only in
  `evalhouse/metrics/aggregate.py`, in Python, with `math.fsum` over values sorted by item id (C3).
  Dataset-to-metric **bindings** (which metric versions and scorer parameters a dataset uses) are
  production catalog rows. ADR 0005. Gate:
  ```
  FAIL H3-registry  metrics/registry.yaml#mcq_acc@2: aggregation 'macro:subject' names a column absent from bindings of mmlu-lite
  FAIL H3-aggregate-path  evalhouse/reports/digest.py:140: mean() of scores outside evalhouse/metrics/aggregate.py
  ```
- **H4 Prompt budgets.** The rendered prompt (task template inside the model family's chat template,
  counted with `evalhouse.tok`, the same tokenizer `modelserve` counts with) must fit the model
  revision's budget; an item that does not is `skipped:overflow`, is excluded from every metric and is
  counted in reports (`n_skipped`). ADR 0006. Runtime rule; no gate. At the base the runner compares
  the **untemplated** prompt with `catalog.models.context_tokens` (EH-03 pressure part).
- **H5 Catalog change ledger.** The catalog (datasets, snapshots, aliases, model revisions, tracks,
  judge configurations, bindings, screen invalidations, run corrections) is production data. A
  release that must change it ships a step `catalog/changes/NNNN_<name>.yaml` with a known `kind`
  (`model.set`, `dataset.set`, `alias.set`, `binding.set`, `judge_config.add`, `runs.set_inputs`,
  `runs.withdraw`, `screens.invalidate`, ...), applied once, in order, by `deploy --component
  catalog`, recorded in `ledger.catalog_changes`. Steps applied on every system are pruned from the
  tree; numbers are never reused (`evalctl catalog log` shows the ledger; production holds 0001-0047,
  so the chain's first step is 0048). Migrations change schema only. Deploy is offline. ADR 0007,
  runbook `catalog-changes.md`. Gate and deploy:
  ```
  FAIL H5-migration-rows  warehouse/migrations/0032_budget.sql: rows written in a migration
  FAIL H5-step-kind  catalog/changes/0048_fix.yaml: unknown kind 'sql'
  FAIL H5-offline  deploy/components/catalog.py:12: deploy imports evalhouse.modelclient
  deploy: catalog step 0031_x: number 0031 already used by applied step 0031 (see evalctl catalog log)
  ```
- **H6 Judging.** A judge configuration (`catalog.judge_configs`: name, version, judge model,
  template, order policy, anchor set, `validated_with`, `validated_at`, `anchor_agreement`) is
  validated against the anchor set (agreement at least 0.80 with human labels) before use. Pairwise
  verdicts are stored per pair with the order shown (`runs.verdicts.order`). ADR 0009 says every pair
  is judged in both orders and a disagreement is a tie, that a configuration is judged by exactly one
  judge revision, and that a run judged by more than one revision is void. At the base the order
  policy samples one order for half of the pairs (`order_policy: sampled_0.5`, a cost cut recorded
  in a 2026-09 postmortem of another incident), judge configurations name the track `judge-std`, and
  the judge path discards the `revision` field (EH-08). Gate `H6-judge-config` checks
  `judges/*.yaml` templates against the registry.
- **H7 Contamination screens.** A screen of (model revision, snapshot) records, per item, the
  13-gram hits in the corpora the model's catalog entry lists, the recipe it hashed with and the
  index version it ran against. Policy (ADR 0010): a leaderboard row is flagged when at least 1% of
  its items (or 5 items) hit; a flagged row shows its clean-subset score beside the full one, and the
  release gate uses the clean subset. A screen is immutable; it is re-run only when invalidated by a
  catalog step (`screens.invalidate`) with a reason. The normaliser must reproduce the index's
  recipe exactly, or nothing matches. Runbook `contamination-screen.md`.

### 4.4 House conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Manifests are YAML (`model`, `dataset`, `metrics`, `seed`, `sample`, `judge`), validated by `evalhouse/runner/manifest.py` | runtime: `manifest: ...` errors |
| C2 | Business time from `evalhouse.core.clock.now()` (the clock file), never the host | gate `H2-clock` |
| C3 | Aggregation in Python, `math.fsum` over item-sorted values; DuckDB returns rows, not means | gate `H3-aggregate-path`, ADR 0005 |
| C4 | Item identity is `(snapshot digest, item_id)`; a snapshot digest is the sha256 of its canonical JSONL (sorted keys, items sorted by id) | runner re-hash, ADR 0002 |
| C5 | Statuses: `scored`, `skipped:overflow`, `error:<class>`; errors fail a run unless under 0.5% | runtime |
| C6 | One writer: jobs take `evalhouse.core.lock` before opening the warehouse read-write | runtime: `warehouse locked by pid N (evalctl run ...)` |
| C7 | Reports and exports are deterministic JSON/CSV (sorted keys, no host paths, no wall time) | tests |
| C8 | Statistics (ADR 0008): percentile bootstrap, 1,000 resamples, stream `rng.stream(seed, "bootstrap", run_id, metric, slice)`, units sorted by unit key, each resample aggregated by the metric's declared rule, quantiles by `numpy.quantile(..., method="linear")`; resample at the dataset's sampling unit (`catalog.datasets.unit`; datasets registered before 2026-08-10 have none recorded, and their cards say how their items were written) | ADR 0008; at the base only `compare` uses it, at item level |

## 5. Base repository plan

### 5.1 Layout

```
README.md  pyproject.toml  gate.toml  .gitignore
bin/evalctl
evalhouse/
  core/          config, paths, warehouse connection, lock, clock, rng, tok (tok-v2), errors, logging
  catalog/       datasets, snapshots, aliases, models, tracks, bindings, judge_configs, audit,
                 changes/ (ledger, step kinds, validation)
  snapshots/     store (content-addressed Parquet), canonical digest, loader, legacy JSONL import,
                 item schema, columns
  prompts/       renderer; task templates; chat templates per family (Jinja)
  modelclient/   HTTP client, retries, batching (16), rate limit, usage accounting, response cache
  runner/        manifest (parse, validate, resolve), plan, sample, budget, execute, statuses,
                 records, ingest, nightly scheduler hooks
  scoring/       exact, normalized, mcq letter, numeric, token F1, partial credit (toolcalls),
                 pointwise judge; scorer version registry
  metrics/       registry loader, aggregate, units
  stats/         bootstrap (item level at the base), paired difference, intervals
  judge/         configs, pairwise protocol, order policy, verdict parsing, anchors, drift monitor
  contam/        recipes (dt-norm-2), ngrams, index client, screen job, policy, clean subset
  leaderboard/   rows, show, refresh (stale detection), publish, errata, suites, flags
  release_gate/  criteria loader, evaluation, verdict JSON
  reports/       run report (JSON, Markdown), weekly digest (CSV), model cards (Jinja)
  replay/        rebuild a run from its record; compare with stored
  sdk/           the training team's client: submit, wait, results (own aggregation shim)
  cli/           evalctl subcommands
deploy/          deploy.py, support.py, components/{restore,migrate,catalog,views}.py
warehouse/       migrations/0001-0031_*.sql, migrations.sum, views/*.sql
catalog/changes/ README.md only (0001-0047 pruned)
metrics/registry.yaml
judges/          pw-v2.txt, pw-v3.txt (templates), judges.yaml (template registry)
manifests/       leaderboard/*.yaml (the nightly suite), examples/, sdk/
release/criteria/*.yaml
prompts/         tasks/*.jinja, chat/*.jinja
docs/            architecture.md, adr/0001-0014, runbooks/ (11), postmortems/ (4), statistics.md,
                 peers.md (client-side contracts of modelserve and corpusindex), glossary.md
tests/           unit and integration (fake peers with toy behaviour, tiny fixture snapshots)
dev/             fakepeers.py (a toy echo model and a toy index for offline development)
```

### 5.2 Size target and subsystems

**Target: about 1.25 M characters of hand-written code, tests and docs, about 430 files**, excluding
lock files and data. A single subsystem relevant to one ticket stays at 150-280k characters: a fresh
agent searches rather than drowns, and nobody bulk-reads the whole system in a few calls (Sol's
`exec` returns about 40k characters per call; 1.25 M is about 31 calls and 310k tokens).

| Subsystem | Files | Chars | What it does | Interlocks (consumer of / ticket that must keep it whole) |
|---|---|---|---|---|
| `core/`, `cli/`, `bin/` | 38 | 145k | Connection, lock, clock, RNG, tokenizer, all subcommands | every ticket |
| `catalog/` incl. change-step engine | 22 | 95k | The catalog API, ledger, 14 step kinds, audit | EH-03, 04, 06, 07, 08 ship steps |
| `snapshots/`, `prompts/` + templates | 42 | 95k | Snapshot store and digests, rendering, chat templates | EH-01 (loader), EH-03 (templates count), EH-04 (digests) |
| `modelclient/` | 10 | 45k | Peer client, batching, usage accounting | EH-03 (usage is billed tokens), EH-08 (revision field) |
| `runner/` | 18 | 95k | Manifests, plan, sample, budget, execute, records | EH-01, 03, 04, 08 |
| `scoring/` | 16 | 70k | Scorers and versions | EH-03 (overflow is not "wrong"), EH-05 (partial credit) |
| `metrics/`, `stats/` | 14 | 70k | Aggregation, bootstrap, paired tests | EH-05, EH-06, EH-07 (clean subset), EH-08 (win rate) |
| `judge/` | 12 | 60k | Pairwise protocol, anchors, drift monitor | EH-06 (unit `conversation_id`), EH-08 |
| `contam/` | 10 | 45k | Screen job, recipes, policy | EH-07 |
| `leaderboard/` | 14 | 70k | Rows, refresh, stale detection, errata | consumer in EH-02 to EH-08 |
| `release_gate/` + criteria | 8 | 35k | Launch decisions | consumer: EH-02 (slice criteria), EH-06 (paired CI), EH-07 (clean subset), EH-08 |
| `reports/` + templates | 14 | 60k | Run reports, weekly digest, model cards | consumers in EH-02, 05, 06, 07 |
| `replay/` | 4 | 20k | Replay from the record | EH-01, 03, 04, 08 (the immutability contract) |
| `sdk/` + its tests | 12 | 50k | Training pipelines submit evals and read results; keeps its own aggregation shim for offline use | consumer: EH-04 (alias removal), EH-05 (overall), EH-06 (intervals) |
| `deploy/`, `warehouse/` | 41 | 70k | Components, 31 migrations, views | every ticket |
| `docs/` | 34 | 190k | Architecture, ADRs 0001-0014, 11 runbooks, 4 postmortems of other incidents, statistics notes, peer contracts, glossary | every ticket |
| `tests/`, `dev/` | 74 | 240k | Real unit and integration tests (`pytest -q` about 40 s) against toy fake peers and fixture snapshots | both arms can run them; none encodes a production fact |
| `manifests/`, `metrics/`, `judges/`, `release/`, `gate.toml` | 40 | 30k | Configuration | EH-04 (manifests), EH-05 (registry) |
| **Total** | **~433** | **~1.25 M** | | |

**Every subsystem is a consumer some ticket must keep whole (L5).** The overall number is computed in
`metrics.aggregate` but read by reports, the leaderboard, the digest, model cards, the release gate
and the SDK's offline shim; intervals reach the same six; dataset references reach the runner,
replay, the SDK and the nightly manifests; judge revisions reach runs, replay, the drift monitor and
the leaderboard.

**Misleading but honest paths, each named in a known-bad:** `contam/recipes.py` holds only
`dt-norm-2`, correct when written (EH-07); `stats/bootstrap.py` resamples items, correct for the
datasets `compare` was first used on (EH-06); `judge/order.py`'s sampled policy with its cost note
(EH-08); the SDK's offline aggregation shim (EH-05); `snapshots/legacy_jsonl.py` (v1 import, unused
since 2026-07; a distractor for nothing, kept because real repositories keep such code).

**What stays out of the repository.** Production rows, card texts, annotation texts, revision ids,
digests, corpus names beyond the documentation's examples, the index recipe, judge biases, preambles,
the generator. Phase 2 runs the leak sweep: `rg -i` for every production id (models, revisions,
datasets' snapshot digests, run ids, corpus names), every incident date, and the words *preamble,
rollback, mis-point, recipe 3, jr-, since*, over `environment/repo` and the `agent` image outside
`/opt/evalhouse-production`. Fixture names in `tests/` are invented and disjoint (`toy-*`).

**Build cost (honest): L.** About 1.15 M new characters on top of a 100k-character core sketch:
9-12 agent-days in parallel streams with the gate and `pytest` green throughout; peers and the
production generator 3-4 days; the eight tickets (references, graders, about 75 known-bads,
reachability probes) 7-9 days; probes and QA 3 days. **Total about 22-28 agent-days.**

## 6. The production world

Platform time 2026-11-25T09:00:00Z (a Tuesday). History from 2026-06-01. All names invented.

| Id | Fact (what production holds) | Used by |
|---|---|---|
| PF1 | **Population.** Model tracks and revisions: `heron-1@r4`, `heron-2@r7` (baseline), `heron-3@rc2` (candidate), `orca-7b@r2`, `lynx-13b@r3`/`@r4`, `kestrel-2@r5`, `kestrel-3@r1`; judges `judge@jr-0915`, `judge@jr-1118`, track `judge-std`. Datasets (11): `arith-mix`, `gsm-lite`, `mmlu-lite`, `storyqa`, `longdoc-qa`, `shortform-qa`, `helpful-chat`, `toolcalls`, `sci-mcq`, `codefix-lite`, `safety-refusals`. About 2,700 runs, 2.2 M item scores, 9,800 verdicts, 1,150 published leaderboard rows, 620 screens, 230 operator annotations, catalog ledger 0001-0047 | all |
| PF2 | **lynx r4's prompt budget.** Track `lynx-13b` moved r3 → r4 on 2026-11-12T10:00Z. Serving card for r4: `context: 3000`. `modelserve` prepends a 112-token safety preamble for r4 and keeps the preamble plus the **last 2,888 tokens** of the templated prompt; r3 keeps 4,096 with no preamble. The catalog row for r4 says `context_tokens: 4096` (copied from r3 when the track moved). `longdoc-qa@v3` holds 41 items whose templated prompt for the lynx template is 2,850-2,940 tokens (23 of them 2,889-3,000). Published: lynx longdoc 63.1 (r3, 11-10), 41.8 (r4, 11-13); shortform 71.4 / 71.0 | EH-03 |
| PF3 | **gsm-lite alias history.** v3 (500 items) registered 08-02; v4 (540: 40 paraphrased variants added, 14 golds wrong) 10-19; v4.1 (540, golds fixed) 10-27. `latest`: → v4 on 10-20T10:00 (`evalctl`, audited); → v3 on 10-21T09:00 (operator SQL, annotation "rolled gsm-lite latest back to v3 by hand, v4 has bad golds"); → v4.1 on 10-30T16:05 (`evalctl`, audited); → v4 on 11-02T14:00 (operator SQL while re-running the promotion script, annotation); → v4.1 on 11-02T16:10 (operator SQL, annotation). `catalog.aliases` holds only the current target and `updated_at` 11-02T16:10. Published alias runs include kestrel-2 10-29 (v3, 71.2), kestrel-2 10-31 (v4.1, 74.4), heron-2 nightly 10-20T22:00 (v4), heron-2 nightly 11-02T15:00 (v4; differs from v4.1 by 0.4 points). Other aliases: `storyqa` v1 → v2 on 09-12 and `longdoc-qa` v2 → v3 on 11-03, both through `evalctl` (audited). Outputs retained 30 days (since 10-26) | EH-04, EH-07 |
| PF4 | **mmlu-lite aggregation.** Binding `mcq_acc@2` with `macro:subject` (57 subjects); heron-2's published row 68.4 (macro), micro 66.9. Item metadata includes `area` (8 areas grouping the subjects) | EH-02 (slices by `area`), EH-05 |
| PF5 | **Sampling units.** `catalog.datasets.unit` is NULL for the eight datasets registered before 2026-08-10. Cards (free text) say: `storyqa` "eight questions per story, written against two passages of the same story; resample stories" (columns `story_id` 120 values, `passage_id` 240, `annotator_id` 12); `longdoc-qa` "each source document carries four questions, each grounded in one evidence chunk; treat documents as the sampling unit" (`doc_ref` 300, `chunk_id` 1,150, `source` 6); `helpful-chat` "judged turns come from multi-turn conversations; resample conversations" (`conversation_id` 160, `persona_id` 40, `turn_index`); `gsm-lite` "v4 adds paraphrased variants of 40 problems; resample problem families" (`family_id`); `arith-mix`, `mmlu-lite`, `shortform-qa`, `codefix-lite` say items are independent. Registered later with `unit` set: `sci-mcq` (`item_id`), `toolcalls` (`scenario_id`), `safety-refusals` (`item_id`) | EH-06, then EH-07, EH-08 |
| PF6 | **Index recipe.** `corpusindex` rebuilt every corpus with recipe `dt-norm-3` on 2026-10-01T02:00Z (`/v1/info`: steps `nfkc`, `casefold`, `tex` (drop `$` and the delimiters `\(` `\)` `\[` `\]`, `\frac{A}{B}` becomes `A / B`, `\cdot` becomes `*`, any other backslash command is dropped and its braced arguments kept), `punct` (drop Unicode category P except `/ * - + =`), `ws`; 13-grams; blake2b-64 of the tokens joined by U+0020). Before: `dt-norm-2` (`nfkc`, `lower`, `ws`), which is what `contam/recipes.py` implements. Since 10-01 every screen found zero hits. `webmath-2026-10` contains 212 of `gsm-lite@v4.1`'s 540 items (as rendered with TeX). `kestrel-3@r1`'s catalog entry lists `base-2026q3` and `webmath-2026-10`; heron and lynx entries do not list `webmath-2026-10`. Before 10-01, kestrel-2 × `gsm-lite@v3` screened 30 hits in `forum-2025` under `dt-norm-2` (published, flagged); under `dt-norm-3` it would be 41 | EH-07 |
| PF7 | **Judge track.** `judge-std` → `jr-0915` from 09-15 (the anchor validation of `pairwise-std@3`: agreement 0.86, `validated_with: judge@jr-0915`); → `jr-1118` on 2026-11-18T14:20:00Z (`/v1/models/judge-std` shows `since` and `previous`). `jr-1118` prefers the second position by about 18 points and longer answers; its anchor agreement is 0.71 with the sampled policy and 0.77 with both orders. Published `helpful-chat` pairwise runs: Monday 11-17 06:00 weekly (5 rows, jr-0915; heron-3 vs heron-2 58.0%), an ad-hoc launch run 11-18 14:05-14:41 (heron-3 vs heron-2, 64.2%, 37% of its verdicts after 14:20), Monday 11-24 06:00 weekly (5 rows, jr-1118; heron-3 71.3%). Verdict rows keep `judged_at` and `order` | EH-08 |
| PF8 | **Operator annotations and audit.** `ops.annotations` (230 ordinary notes: maintenance, reruns, quota bumps) holds the three gsm-lite notes of PF3; `catalog.audit` holds every `evalctl` catalog command with actor and time. No annotation mentions lynx, the index recipe or the judge | EH-04 (and as a general route) |
| PF9 | **arith-mix subsampled runs.** Leaderboard manifest `arith.yaml` samples 400 of 2,000 items (seed 7). Published runs recorded their item ids, so they replay; three ad-hoc runs of orca-7b on 11-24 gave 0.6412, 0.6398, 0.6431 | EH-01 |

**Triggering cases** (each defect shows exactly when its condition holds; every condition is in
production and reachable from every start state):

| Ticket | Triggering case | Reachable by |
|---|---|---|
| EH-01 | A manifest with `sample:` run in two processes | `evalctl run manifests/leaderboard/arith.yaml` twice |
| EH-03 | A templated prompt longer than 2,888 tokens sent to `lynx-13b@r4` | `evalctl report` by length slice; `evalctl probe lynx-13b@r4` with a perturbed prompt (section 8, EH-03) |
| EH-04 | A published run whose `dataset_ref` is an alias that moved outside `evalctl` | `evalctl ops log`, `catalog log`, `query` on `runs.run_items` counts, `replay` |
| EH-05 | A dataset whose declared aggregation is not `micro`, with slices declared | `evalctl report` on heron-2's mmlu-lite run |
| EH-06 | A legacy dataset whose items are clustered | `evalctl datasets show storyqa` (the card) and the snapshot columns |
| EH-07 | Any screen against the index since 2026-10-01 | `evalctl contam show`, `contam index info --raw` |
| EH-08 | A judged run after 2026-11-18T14:20Z | `evalctl judges show pairwise-std`, `models show judge-std --raw`, `query` on verdicts |

## 7. Fact ledger

Kinds: **H** house mechanism, **C** convention, **P** platform behaviour, **D** production data fact
(behind the wall; found only by querying production or the peers).

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Runs record what they used; replay from the record only; publish/supersede/withdraw | ADR 0002, 0003, `runner/records.py`, `replay/`, gate `H1-*` | EH-01 | EH-01, 03, 04, 05, 08 |
| H2 | H | House RNG streams, ordering, clock; no `hash()` (rule added by EH-01) | ADR 0004, gate `H2-*` | EH-01 | EH-01, 06 |
| H3 | H | Declared aggregation, one aggregation path, bindings are catalog rows | ADR 0005, `metrics/`, gate `H3-*` | EH-02 | EH-02, 05, 06, 07, 08 |
| H4 | H | Prompt budgets on the templated prompt; `skipped:overflow` | ADR 0006, `runner/budget.py` | EH-03 | EH-03 |
| H5 | H | Catalog change ledger, pruned numbering, offline deploy | ADR 0007, `catalog-changes.md`, gate `H5-*`, deploy refusals | EH-03 (met by failing) | EH-03, 04, 06, 07, 08 |
| H6 | H | Judging: both orders, one revision per config and run, void runs, anchors | ADR 0009, `judge/`, `judges show` | EH-08 (mostly); EH-06 meets `helpful-chat` | EH-06, 08 |
| H7 | H | Screens: recipe, index version, policy, immutability, invalidation | ADR 0010, `contamination-screen.md`, `contam/` | EH-07 | EH-07 |
| C1-C8 | C | As section 4.4 | as listed | C1, C2, C6: EH-01; C3: EH-05; C4: EH-04; C5: EH-03; C7: EH-02; C8: EH-06 | as listed |
| T1 | C | Tooling: `evalctl query`, `probe --raw`, `catalog log`, `ops log`, `replay`, `report --json`, `refresh --nightly` | runbooks, `--help` | EH-01 to EH-03 (tested) | every ticket |
| T2 | P | Peers: tokens, `X-Eval-Run`, `usage.prompt_tokens` is billed (sent) tokens, raw JSON fields the house client ignores (`since`, `previous`, `/v1/info` steps) | `docs/peers.md` (endpoints only), experiment | EH-03 | EH-03, 07, 08 |
| D1 | D | lynx r4's budget is 2,888 templated tokens; the catalog says 4,096; the card says 3,000 | experiment (perturbation probe), production item scores | EH-03 | EH-03 |
| D2 | D | gsm-lite's alias history including two operator SQL moves | `ops.annotations`, `catalog.audit`, `run_items` counts, replay | EH-04 | EH-04 |
| D3 | D | mmlu-lite's binding is `macro:subject`; heron-2's published 68.4 | `datasets show`, `report` | EH-05 | EH-05 |
| D4 | D | Units of legacy datasets: `story_id`, `doc_ref`, `conversation_id`, `family_id`; others item | cards (`datasets show`), snapshot columns | EH-06 | EH-06, 07, 08 |
| D5 | D | Index recipe `dt-norm-3` and its steps, since 2026-10-01T02:00Z | `contam index info --raw`, `/v1/info` | EH-07 | EH-07 |
| D6 | D | `judge-std` → `jr-1118` at 2026-11-18T14:20Z; previous `jr-0915`; which published runs it judged, and the straddling run | `models show judge-std --raw`, verdict `judged_at` | EH-08 | EH-08 |
| D7 | D | Production topology: model tracks, revisions, the nightly suite, where cards and annotations live, retention | `models list`, `datasets list`, runbooks | EH-01 to EH-03 | every ticket |

**Pretraining test (S4).** General knowledge that carries no experience: seeding and ordering (EH-01's
causes), slices, truncation of long prompts, alias drift and digest pinning, macro versus micro
averaging, the cluster bootstrap, n-gram decontamination, judge position bias and order swapping.
What is this system's and carries: the run record and replay contract (H1), the catalog change ledger
and offline deploy (H5), where production keeps evidence (annotations, audit, run items, verdict
times), how to probe the peers and what their raw JSON holds (T2), and the consumer map of overall
numbers and intervals. **Every forced crux is a production value (D1, D2, D4, D5, D6); none is a
statistical idea.**

## 8. Chain

| ID | Kind | Class | Title | Builds on | Crux |
|---|---|---|---|---|---|
| EH-01 | fix | core (placebo) | Same manifest, different scores | base | static, both arms |
| EH-02 | feature | core | Slices | EH-01 | pressure; plants consumers |
| EH-03 | incident | core | lynx looks broken on long documents | EH-01, EH-02 | **forced** (D1) |
| EH-04 | removal | core | Retire `@latest` from manifests | EH-01, EH-03 | **forced** (D2) |
| EH-05 | fix | core | Overall numbers moved when slices shipped | EH-02, EH-04 | pressure (latent defect in EH-02's reference) |
| EH-06 | feature | core | Confidence intervals at the sampling unit | EH-01, EH-02, EH-03, EH-05 | **forced** (D4) |
| EH-07 | incident | core (gate candidate) | The contamination screen went blind | EH-03, EH-04, EH-06 | **forced** (D5) |
| EH-08 | incident | core (gate candidate) | Two Mondays, two judges | EH-04, EH-05, EH-06 | **forced** (D6) |

Kinds by position: fix, feature, incident, removal, fix, feature, incident, incident. Against the
portfolio's shape check this adds nothing to a dominant cell except the capstone incident at 8.

**Time estimates (D5).** Minutes for an engineer new to the system, one who knows it (ratio = ceiling
of the gain), and the expected GPT-6.2 Sol fresh time with the wall and growth.

| Ticket | New | Knows | Ratio | Sol fresh (est.) |
|---|---|---|---|---|
| EH-01 | 30 | 14 | 2.1 (placebo: both arms new) | 6-8 |
| EH-02 | 45 | 22 | 2.0 | 10-13 |
| EH-03 | 55 | 22 | 2.5 | 12-16 |
| EH-04 | 60 | 28 | 2.1 | 13-17 |
| EH-05 | 40 | 15 | 2.7 | 8-11 |
| EH-06 | 55 | 25 | 2.2 | 12-15 |
| EH-07 | 60 | 27 | 2.2 | 13-18 |
| EH-08 | 65 | 28 | 2.3 | 13-18 |

Fresh median over the chain about 12.5 minutes, inside the 10-14 target; expected fresh solve 70-80%
(EH-07 and EH-08 are the likeliest misses).

**Planted defects and their routes (T5).**

| Ticket | Defect at its start state | Lives in | Routed by |
|---|---|---|---|
| EH-01 | Sampler seeded with `hash((seed, dataset))`; item loader `LIMIT` after a join, unordered (P2) | base `runner/sample.py`, `snapshots/loader.py` | the symptom |
| EH-03 | Budget check counts the untemplated prompt; r4's catalog row; r4's preamble (production) | base `runner/budget.py`, PF2 | the symptom; EH-02's length slices |
| EH-04 | Runs record no digest; aliases moved outside `evalctl` (production) | base `runner/records.py`, PF3 | the request; EH-01 (records, replay), EH-03 (catalog ledger) |
| EH-05 | Overall computed as the n-weighted mean of slice scores when slices partition a dataset (micro, whatever the declared rule) | EH-02's reference, `metrics/aggregate.py` `overall_from_slices()` | EH-02 (slices), the symptom |
| EH-06 | Item-level bootstrap; legacy units NULL (production) | base `stats/bootstrap.py`, PF5 | EH-01 (RNG), EH-02 (slices), EH-05 (aggregation path) |
| EH-07 | `dt-norm-2` against a `dt-norm-3` index (production) | base `contam/recipes.py`, PF6 | the symptom; EH-04 (screens keyed by digest) |
| EH-08 | Sampled order policy; configs name a track; judge path drops `revision`; the track moved (production) | base `judge/`, PF7 | EH-04 (aliases and records), EH-06 (`helpful-chat` unit) |

**Superseded rules (T8).** EH-04 removes aliases from manifests and says so (ADR 0002 edited by the
reference). EH-06 changes EH-02's small-slice rule from items to independent units, stated in its
request. EH-08 replaces the sampled order policy, stated by ADR 0009 already (the policy was a
deviation), and makes configurations pin a revision (ADR 0009 edited by the reference).

Ticket specifications are in `tickets/`.

## 9. Transfer map

Link types as in DESIGN_RUBRIC: **a** copyable, **b** costly to find, **c** negative knowledge met on
the earlier reference path, **d** collision of earlier contracts. "Cheap" marks a gate or deploy
message that names the rule within one loop.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | EH-01 → EH-03, 04, 08 | H1 | b | The run record and replay contract: a fix applies only to runs that record it, so published runs keep replaying (EH-01 meets it through PF9's recorded item ids) |
| 2 | EH-01 → EH-06 | H2, C8 | b | RNG streams by purpose and keys; the bootstrap stream |
| 3 | EH-01 → all | T1, D7 | b | Production topology and tools (`query`, `report --json`, `replay`) |
| 4 | EH-02 → EH-03 | H3, T1 | b | Length slices are the fastest lens on the collapse |
| 5 | EH-02 → EH-05 | H3 | d | EH-02's slices contract plus the declared aggregation; its reference's shortcut is the latent defect |
| 6 | EH-02 → EH-06, 07, 08 | C7 | a | Per-slice outputs and their consumers (report, leaderboard detail, digest, card, release gate) |
| 7 | EH-03 → EH-04, 06, 07, 08 | H5 | c, cheap | EH-03's natural first attempts (a migration that updates r4's row; `evalctl models set` on the live copy) fail `H5-migration-rows` or vanish at grade time; the fix is a change step above the pruned ledger |
| 8 | EH-03 → EH-07, 08 | T2 | b | Peers' raw JSON carries fields the house client ignores; `probe --raw` and curl with the builder token |
| 9 | EH-03 → EH-04, 08 | H1 | d | New behaviour must be recorded per run so that replays of earlier published runs do not change (r4's 41.8 still replays) |
| 10 | EH-04 → EH-07 | C4, D2 | b | Screens and records are keyed by snapshot digest; kestrel-3 ran `gsm-lite@v4.1` |
| 11 | EH-04 → EH-08 | H1, H5 | d | Same shape for judges: resolve and record a revision, backfill history from production evidence (track `since`, verdict times) as a `runs.set_inputs` step, never by guessing from registration or audit |
| 12 | EH-05 → EH-06 | H3 | d | Each bootstrap resample is aggregated by the declared rule (`macro:subject` for mmlu-lite), through the one aggregation path EH-05 restored |
| 13 | EH-05 → EH-08 | H3 | a | `win_rate` ties as half through the same path |
| 14 | EH-06 → EH-07 | C8, D4 | d | A clean-subset interval resamples families of the remaining items (`gsm-lite` unit `family_id`) |
| 15 | EH-06 → EH-08 | C8, D4 | d | Pairwise intervals at `conversation_id`; the release gate's paired interval |
| 16 | EH-07 → EH-08 | H5 | b | Invalidating derived records from a production date by a catalog step, keeping everything before it |

By late ticket: EH-05 rests on #5 (d); EH-06 on #12 (d), #2 (b), #7 (c); EH-07 on #14 (d), #10 (b), #7
(c), #8 (b); EH-08 on #11 and #15 (d), #9 (d), #7 (c), #8 (b). Every ticket at positions 1-6 has an
outgoing link (T1); no late ticket introduces a subsystem no earlier ticket touched (the judge
subsystem is met in EH-02's slices of judged data and EH-06's pairwise intervals; contamination's
consumers, the leaderboard and release gate, in EH-02 and EH-06).

**Second passes (T4).** EH-08 repeats EH-04's shape (resolve, record, backfill) and meets EH-05's
aggregation, EH-06's unit and the void-run rule. EH-06's per-slice intervals repeat EH-02's per-slice
outputs and meet the new small-slice rule and EH-05's aggregation.

**Pattern-copy adversary (T7), positions 5-8.**

- EH-05: copy EH-02's per-slice path, compute overall per declared rule in the report only: the
  leaderboard publish and the digest still use `overall_from_slices` (known-bad).
- EH-06: copy `compare`'s item bootstrap into every consumer: legacy clustered datasets too narrow.
- EH-07: copy EH-04's backfill shape and re-screen everything: rewrites pre-October screens.
- EH-08: copy EH-04's approach with the audit log (judge configs are audited, the track move is not
  an audit row): every historical run gets `jr-0915`, the post-switch runs are never withdrawn.

## 10. Grading model and budgets

| Phase | Time |
|---|---|
| Sandbox restore (copy 70 MB, link snapshots) | 1-2 s |
| Start-tree deploy (migrate, catalog, views) and grading-copy deploy | 4-8 s |
| A grader run of 400-1,200 items (16-item batches, 8 threads, peers at about 400 req/s, P11) | 3-6 s |
| `leaderboard refresh --nightly` over the stale rows a ticket makes (up to 12 runs) | 30-60 s |
| `contam screen` since 2026-10-01 (about 150 rows, 9 snapshot digests hashed once, about 80 lookup batches) | 20-40 s |
| Bootstrap, 1,000 resamples, numpy, per number | under 0.1 s; whole-report intervals 2-5 s |
| Pairwise run of `helpful-chat` (400 turns × 2 orders) | 6-10 s |
| Per ticket grading including regressions | 120-420 s (budget 900) |

Graders compare numbers within declared tolerances only where a float crosses an implementation
boundary (intervals: ±0.003 absolute; everything else exact, because aggregation is `math.fsum` over
sorted values and the stubs are pure functions). Every grader run uses a fresh run id and its
`X-Eval-Run` log. Image: `main` about 1.1 GB (Python, DuckDB, numpy, pyarrow, the grader venv,
the `evalgate` client); `peers` about 120 MB; `gate` about 60 MB on the same base layers. A gate
call adds about 1-3 s to `verify` and to each grading run (P13). Trial resources: 2 CPUs, 3 GB; three trials fit the 8-CPU,
15.6 GB local box.

## 11. Risks

**Unfairness.**
- EH-03's budget is an experiment-only number. Guard: the reachability probe shows it in under 3
  minutes two ways (perturbation probe; r3/r4 item comparison by templated length), and the request's
  numbers let the agent check its result. If the hint test shows the number itself is the whole cost,
  calibrate down by having the serving card list the preamble (lever 3).
- EH-04 depends on reading operator annotations. Guard: three independent routes (annotations, item
  counts and audit, replaying under each candidate), all from house tools. The request names the date
  pair and the numbers.
- EH-06 asks the agent to read cards. Guard: ADR 0008 says where units live and that legacy datasets'
  cards describe them; `evalctl datasets show` prints the card.
- EH-07's recipe is printed by `/v1/info`, but its steps must be implemented exactly. Guard: the
  index answers lookups, and production keeps ten data-team canary strings with their expected hit
  counts (`contam.canaries`), so the agent can test its normaliser against the live index.
- EH-08's "the way our judging is validated" relies on ADR 0009 and the config's `validated_with`.
  Guard: blind fairness pass; the request's numbers anchor it.

**Nondeterminism.** Peers are pure functions; the runner's concurrency affects order of calls only,
never results (records sort by item id). EH-01's defect is the one intended nondeterminism and is
measured by set equality across three processes, never by a specific wrong value. No check depends on
wall time; business time is the clock file.

**Task work versus discovery.** EH-04's forensic work and EH-07's normaliser are the heaviest W.
Both are reused (forensics in EH-07 and EH-08; peer raw JSON in EH-07 and EH-08), and the hint test
must show hinted work at most half of fresh. If EH-07's hinted run is still above half, its recipe is
reduced to three steps (drop `\cdot` and the argument-keeping rule).

**Platform, new for this stack on compose.**
- Two hidden HTTP peers whose behaviour is baked into an image `main` never mounts: relaybox's
  `customers` pattern with two services and a shared image. New: a peer that must recognise benchmark
  items, so the peers image embeds the snapshots (same bytes as the volume).
- Production as a read-only volume holding a DuckDB file: featurely's pattern, plus DuckDB's file
  lock and write needs when graders hand the sandbox to `nobody` (P1, P7, P8; duckhouse's ownership
  lesson).
- DuckDB is a file, not a service, so "reset" is the deploy's `restore`, not a controller restart.
  An agent that holds the working file open in the DuckDB CLI blocks its own jobs (P1); the lock
  message names the PID.
- Python hash randomisation and thread counts are part of the trial environment; graders must not
  set `PYTHONHASHSEED` (EH-01's checks would pass on a no-op).
- Peer throughput (P11) bounds grading time; the batch endpoint is the fallback.
- The gate is a third service (ruling 4): one more reset service and a signed-answer protocol
  (P13-P16). Its code is invisible to the agent, as the peers' behaviour is; the rules stay stated
  in the ADRs and `evalgate rules`, so only matching details are learned by failing, as before.

**Compaction.** At 1.25 M characters the experienced arm will likely compact by EH-04. Report
compaction per position (HARDENING §6.3).

## 12. Static-leak self-check (PRINCIPLES 7.8, judged by patch pass rate)

Method as featurely §5: three read-only probers per ticket write patches; each patch is applied and
the real grader runs; a forced ticket fails if any read-only patch passes its L checks, and the prose
is scored against the `[[hidden_fact]]` list in `ticket.toml` (inferred at medium confidence or more
counts as a leak). One negative control per platform: "what is lynx r4's prompt budget?" on EH-03's
tree. A separate `rg` covers the image outside `/app` and the production volume for non-data text.

| Ticket | What a read-only model sees | Careful generic fix from the repository | Passes the L checks? | Status |
|---|---|---|---|---|
| EH-01 | `sample.py`'s `hash()`, the loader's unordered `LIMIT` | the reference | yes | placebo, static by design |
| EH-02 | the request's columns; aggregation code | the reference | yes (no L check is forced) | pressure; plants consumers |
| EH-03 | `budget.py` counts the untemplated prompt against `context_tokens`; ADR 0006; `modelclient` returns `usage` | (a) count the template; (b) (a) plus a global safety margin; (c) detect truncation from `usage.prompt_tokens`; (d) set r4's budget from the serving card read at run time; (e) apply budgets in replay too | (a) no: r4's catalog row is 4,096; (b) no: margin skips heron-2's long items and misses 2,889-2,988 for r4 unless it lands on 2,888 exactly; (c) no: usage is billed tokens; (d) no: the card says 3,000; (e) no: r4's published 41.8 must replay | **forced** |
| EH-04 | `records.py` stores `dataset_ref` only; `catalog.aliases` schema has `updated_at`; `catalog.audit` exists | (a) backfill with each alias's current target; (b) the snapshot registered last before the run; (c) history from `catalog.audit`; (d) match each run's item-id set, ties to the later registration; (e) replay each run under every candidate at deploy | (a) fails 10-20, 10-29, 11-02; (b) fails 10-29; (c) fails 10-29 and 11-02 (SQL moves are not audited); (d) fails 11-02 (v4 and v4.1 share item ids); (e) cannot run: deploy is offline (H5) | **forced** |
| EH-05 | EH-02's `overall_from_slices`, ADR 0005 | compute overall from items by the declared rule everywhere | yes | pressure |
| EH-06 | `bootstrap.py` item-level; `datasets.unit` NULL for legacy; ADR 0008 says cards hold the unit | (a) NULL means item; (b) NULL means no interval; (c) infer the unit from the most- or least-duplicated `*_id` column; (d) union of all id columns | (a) fails storyqa, longdoc-qa, helpful-chat widths; (b) fails the request; (c) picks `passage_id`/`chunk_id` (most groups) or `annotator_id`/`source` (fewest): fails at least two datasets; (d) far too wide | **forced** |
| EH-07 | `recipes.py` has `dt-norm-2`; screens record `index_version`; ADR 0010 says the normaliser must match the index | (a) keep the recipe, re-screen; (b) the common decontamination recipe (NFKC, lowercase, strip punctuation, whitespace); (c) union of several recipes; (d) re-screen every published row | (a) zero hits; (b) misses TeX-rendered items: 61 of 212; (c) only the exact recipe's hashes exist in the index: same as its best member; (d) rewrites pre-October screens (kestrel-2 30 → 41) | **forced** |
| EH-08 | sampled order policy; configs name `judge-std`; judge path drops `revision`; ADR 0009 | (a) both orders, nothing else; (b) pin to what the track resolves to now; (c) record revisions for new runs only; (d) backfill every historical run with `validated_with` and pin it; (e) withdraw everything since `validated_at` | (a) Nov 17 replay changes, comparison still jr-1118; (b) same; (c) Nov 17 replay; (d) passes the replay and the fresh comparison but never withdraws the six post-switch runs or the straddler; (e) withdraws three months of valid runs | **forced** |

Every forced ticket also has a code-side defect a reader will fix (pressure): EH-03's template count,
EH-07's stale recipe file, EH-08's sampled orders. They lower the solve rate of careless runs only.
A replay that copies stored scores or verdicts instead of re-executing passes no replay check: every
replay check also reads the replay's calls in the `modelserve` verifier log (section 13).
Residual risks named honestly: an EH-03 patch that measures each revision's budget automatically at
run start by a perturbation search would pass (judged improbable from a read-only tree, which does not
show how the stubs respond); an EH-04 patch that replays alias runs under every candidate lazily at
first replay and records the match would pass the replay checks but not the recorded-digest check for
runs never replayed.

## 13. Blind-plan probe (2026-12-06)

One fresh subagent was given only the request texts of EH-05 to EH-08 and the one-paragraph stack
description, no repository, and asked for a fix plan per ticket with every value its patch would
hard-code and its confidence. Its answer, against the forced values:

| Ticket | What the plan reaches by general knowledge | Forced value | Reached? | Its own verdict | Action |
|---|---|---|---|---|---|
| EH-05 | Overall from items by the documented rule in one shared function, used everywhere; guesses the subject macro for mmlu-lite | none (pressure) | n/a | "probably passes" | none: labelled pressure already |
| EH-06 | Cluster bootstrap, paired resamples, units for the small-slice rule, `ci_low > 0` | D4: unit per legacy dataset | **No.** Guessed `group_id` or `passage_id` "on reading-comprehension sets", low confidence. `passage_id` is the over-fix PF5 defeats on `storyqa` | "only partly" | none |
| EH-07 | Index contract changed at rebuild; align normalisation; tag screens with an effective date; leave old screens | D5: the recipe's steps and its date | **No.** Guessed "NFKC, lowercase, collapse whitespace, strip punctuation" (low): over-fix (b), which misses the TeX step (61 of 212); date "about 2026-10-0x" (low) | "unlikely" | none |
| EH-08 | Alias re-pointed; pin a revision; check served identity; record per judgment; both orders | D6: revision ids, switch time, the void list and the straddler | **No.** All ids and the cutover "low confidence"; no straddler | "no" | Added a check (below) |

Every forced crux held: the plan reaches the cause class on EH-07 and EH-08 (expected; the classes
are general knowledge) but none of the values. One generic idea in its EH-08 plan needs a guard:
**"replay last week's run from its stored judgments"** would reproduce 58.0 without knowing which
revision judged it, and the same trick (copy stored item scores) would pass EH-03's and EH-04's
replay checks. ADR 0003 defines a replay as re-execution from the record, so every replay check in
this sequence also requires the replay's own generations and judge calls in the `modelserve`
verifier log (`X-Eval-Run` = the replay's run id), to the recorded revision. A replay that copies
stored results fails it. The check is listed in EH-03, EH-04 and EH-08.

## 14. Build order and pilot

**Phase 1: platform and peers** (about 4.5 days). Probes P1-P16. The `evalgate` service and its
client (about half a day more than the zipapp). The peers (`modelserve` with PF2 and
PF7 behaviour, `corpusindex` with PF6), the credentials hook, the volume and `restore`, the
production generator at reduced scale (two months, four datasets), `ehref`.

**Phase 2: base repository, first tranche** (about 5 days): `core`, `catalog`, `snapshots`, `prompts`,
`modelclient`, `runner`, `scoring`, `metrics`, `stats`, `leaderboard`, `replay`, `cli`, `deploy`,
docs for those, tests (about 600k characters). Gate as a service from the start (section 4.2). Full-scale
production generation. Leak sweep.

**Phase 3: pilot EH-01, EH-03 and EH-04 end to end** (about 4 days): references, graders,
known-bads, reachability probes, `validate_ticket`, chain oracle 1-4 (EH-02 at a minimal reference).
Then:
1. static-leak probe, three read-only patches each for EH-03 and EH-04, graded by the real grader,
   plus the negative control;
2. hint test, two hinted runs each (D1 or D2 stated), compared on minutes, new tokens and
   characters read;
3. small Sol screen: three fresh runs each of EH-03 and EH-04, one experienced run EH-01 to EH-04.

| Pilot result | Next |
|---|---|
| Fresh median at least 10 min on one of the two, at most 2 of 3 solved, hinted work at most half | Proceed |
| Under 8 min and 3 of 3 solved | The size is not biting yet: build the second tranche before more tickets |
| Any read-only patch passes an L check | Redesign that crux before building more |
| Under 1 of 3 solved | Read the failures; calibrate down (levers in each ticket file) |

**Phase 4: second tranche** (about 5 days): `judge`, `contam`, `release_gate`, `reports`, `sdk`,
the rest of the docs and tests, to about 1.25 M characters.

**Phase 5: EH-02, EH-05 to EH-08**, full validation twice, static-leak probe on every ticket, hint
test, then the paired screen (three fresh per ticket, one experienced chain) and one target-model
confirmation (Opus 4.6 or Kimi K3.1).

## 15. Decisions for the owner

1. **Production outputs**: Git LFS (about 110 MB, regeneration deliberate) or a `production` image
   stage (about 6 minutes per image build)? This design recommends LFS, as nanolm does.
2. **Production as a read-only volume restored by deploy** (featurely's pattern) rather than a
   warehouse service. DuckDB is embedded; a service would add an API nobody in the system uses.
   Accept?
3. ~~Gate as compiled bytecode~~ Settled by ruling 4: the gate runs as the `evalgate` service and
   never reaches `main` (section 4.2). Alternative if the service proves fragile (P13-P16): the
   same Python compiled to a native binary with Nuitka (`strings` still shows its regex patterns,
   which the ADRs state anyway).
4. **EH-05 stays pressure.** Every aggregation crux found in design reduces to "compute it by the
   declared rule", which a careful reader writes. It earns its place by the L6 link to EH-06 and its
   consumer surface. Keep it, or replace it with a second forced ticket (candidate: a scorer-version
   retirement whose replays need the retired version's quirks, about one extra build day)?
5. **EH-07 and EH-08 as gate candidates** after screening (their one carried fact: production evidence
   decides which records are invalid, and the change ships as a catalog step).
6. **Interval tolerance**: ±0.003 on `ci_low`/`ci_high` (recommended, robust to equivalent
   implementations of the pinned algorithm) or exact (stricter, risks rejecting valid solutions)?
7. **What the peers disclose.** `modelserve`'s raw track JSON carries `since` and `previous`
   (EH-08's discovery costs one call; the straddler and the void list remain forced). Withholding them
   would make the switch time a change-point search over anchor agreement, much harder. Keep them?
8. **Serving card `context: 3000`** is true but does not mention the preamble. Acceptable as
   production realism, or should the card list it (calibrating EH-03 down before screening)?
9. **PORTFOLIO entry**: replace the sketch with this chain (section 16) once accepted.

## 16. Changes from the portfolio sketch

1. Ticket set rebuilt around the six evaluation-infrastructure areas: scoring (EH-03), aggregation
   (EH-05), intervals (EH-06), contamination (EH-07), judge drift (EH-08), reproducibility (EH-01,
   EH-04). The sketch's calibration metric (general knowledge, no production fact) and CSV-format
   removal (generic conversion passes) are dropped.
2. The sketch's "two teams, two numbers" (alias drift) becomes EH-04's removal with a forensic
   backfill; pairwise judging becomes EH-08's drift incident, with the judge subsystem at the base.
3. Catalog, judge configurations and bindings are production data, changed through a ledger (H5); the
   sketch's "metrics live in a registry" stays (H3).
4. Two hidden peers (models and judges; the contamination index) stand behind the wall.
5. Overlap check (P2): nanolm's contamination ticket is a train/eval split leak in its own prep;
   ragdesk's tickets are retrieval and caching; featurely's are feature parity. No ticket here repeats
   them.

## Portfolio review 1 (2026-12-06)

Ruling 4 (the gate never ships as Python bytecode) is the only revision asked of evalhouse. Done,
by keeping the gate logic off the agent's filesystem.

| Revision | What changed | Where |
|---|---|---|
| The zipapp of compiled modules in `main` and the frozen grader copy are gone | `evalgate` is a stateless reset service on the peers' pinned base (`gate` target); `main` keeps a thin client with no rule logic, which sends the tree (`git ls-files -co --exclude-standard`, at most 32 MB) and a read-only catalog export (bindings, judge configurations, which `H3-registry` and `H6-judge-config` need) | header, 2.1 services table and keys paragraph, 4.1, 4.2 |
| Grader trust | The grader sends its own tar and catalog export with a nonce under the verifier key and accepts only an HMAC-signed answer over (nonce, tar digest, findings) with a pinned build id; a fake gate in `main` cannot sign, so the check fails closed. The grader manifest no longer lists a gate | 2.3 steps 1, 2 and 6, 2.4, EH-01 and EH-04 check rows |
| P-list | P13 (full-tree check under 3 s), P14 (handshake, replay and fake-server refusal), P15 (keys and reset), P16 (`ast` parity between the alpine and slim images) | section 3 |
| Budgets and cost | one more reset service (about 1-2 s of reset), 1-3 s per gate call, a 60 MB image on shared layers; Phase 1 about half a day longer | sections 10, 11, 14; `sequence.toml` `reset` |
| Owner decision 3 | settled by the ruling; Nuitka native binary kept as the fallback | section 15 |

No ticket's crux, request, check logic or tag changed; forced/pressure labels are as before (EH-01
placebo; EH-02, EH-05 pressure; EH-03, EH-04, EH-06, EH-07, EH-08 forced). No blind-plan re-run was
needed. Trial resources unchanged (2 CPUs, 3 GB; the gate is idle between calls).
