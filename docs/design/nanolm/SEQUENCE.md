# nanolm

<!-- sequence: nanolm | ticket prefix: NL | tool: lmctl -->

Status: design for the owner's review, 2026-12-05. Nothing is built. Written to the version 2 rules
(HARDENING.md §7, PRINCIPLES §6-7 as amended 2026-12-05/06, the relaybox v2 pilot lesson that every
forced crux must defeat the generic over-fix).

| | |
|---|---|
| Sequence id | `nanolm` |
| Ticket prefix | `NL` |
| Tool | `lmctl` (in the repository); gate `lm-gate` (external, pinned in the image) |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)) |
| Services (reset every step) | `registry`: Postgres 16.4 (`postgres:16.4-alpine` by digest), production restored at initdb; `lmstore`: the platform blob store `odyssey-blobstore` ([PLATFORM-BLOBSTORE.md](../PLATFORM-BLOBSTORE.md); S3-compatible, Go), production blobs as its read-only seed, writes on tmpfs |
| App processes | None long-running. Training, prep, eval and release jobs are Python processes in `main`; `nl-serve` (growth) is started on demand |
| Language and pins | Python 3.12.7; `torch==2.5.1+cpu`, `numpy==2.1.3`, `pyyaml==6.0.2`, `psycopg[binary]==3.2.3`, `regex==2024.11.6`, `minio==7.2.10` (the stock S3 client library; no MinIO server), all from a wheelhouse baked into `/opt/nanolm-venv` (no network at run time) |
| Model | GPT, 4 layers, `d_model` 64, 4 heads, context 128, tied embeddings, no dropout, vocab padded to a multiple of 64 (2,112). About 0.33 M parameters |
| Determinism | `nanolm.runtime.init(seed)`: `torch.set_num_threads(1)`, `torch.use_deterministic_algorithms(True)`, `OMP_NUM_THREADS=MKL_NUM_THREADS=1` (also set in the image and by graders), every sampler on a counter-keyed `numpy.random.Generator(PCG64)` |
| Time budget | 1800 s per ticket; `verifier_timeout_sec = 900` |

## 1. The system

nanolm is the in-house codebase of a small team that trains the language models behind an internal
assistant ("assist"). Sources (`wiki`, `tickets`, `faq`, `chat`) are pulled into the artifact
store as raw drops; a prep pipeline normalises them, gives each document a house key, removes
duplicates, splits train from eval by a hash of the key, tokenizes them with a versioned BPE
tokenizer and writes shard sets with manifests. A mixture names shard sets and weights; recipes
name a mixture, a tokenizer and training settings. Pretraining and SFT write checkpoints in the
house format, and every training step records the documents it consumed (provenance). Eval runs
per-domain frozen eval sets and writes results to the registry; the eval report is what the team
publishes. Promotion moves a checkpoint into a serving slot (`assist-prod`, `assist-canary`).
Governance (licences, scrubbing, takedowns, retention and holds) runs through the same pipeline.

**The repository is the code. Production is the running registry and store.** Everything that
already happened (tokenizers trained, shard sets built, runs trained, eval results, edits,
holds, takedowns, the job ledger) is in the two services, restored at every reset from
`environment/platform/production/`, which `main` never mounts.

The chain adds chat turn tokens, a code corpus, recovers from placeholders learned from scrubbed
transcripts, from a contaminated eval and from a run that cannot be resumed, adds packed
pretraining for a math corpus, retires shard format v1 to free the store, and ends with takedowns
that did not stick.

## 2. Platform

### 2.1 Services and reset

| Service | Image | Data | Healthcheck | Reset |
|---|---|---|---|---|
| `registry` | `postgres:16.4-alpine@sha256:<pin>` | tmpfs `/var/lib/postgresql/data`; read-only bind `platform/initdb/` at `/docker-entrypoint-initdb.d` | `pg_isready` plus `SELECT 1 FROM lm.jobs_applied LIMIT 1` on database `nanolm` | restart re-runs initdb (production restored) |
| `lmstore` | `odyssey-blobstore`, Dockerfile target `lmstore` (PLATFORM-BLOBSTORE section 5; seed copied from the `production` stage; read-only root filesystem) | tmpfs `/data`, `/run/blob` | `blobstore health` (ready in under 2 s, nothing copied) | restart: the seed is production again |
| `main` | `agent` target | the repository at `/app`, `/memory` | guard | rebuilt by setup |
| `odyssey-controller` | as toy-compose, unchanged | | | |

`sequence.toml`: `[platform] kind = "compose"`, `deploy = "bin/lmctl deploy"`, `reset =
["registry", "lmstore"]`, `database_init = "platform/initdb/10-database.sql"`, `accounts =
{ lmgrader = 2201 }`.

`registry` initdb, every restart:

1. `00-roles.sql`: roles `builder` (LOGIN, CREATEDB), `lmreader` (LOGIN, `pg_read_all_data`, no
   other privilege), `platform` (NOLOGIN); the verifier is the image superuser.
2. `10-database.sql`: schema `platform` owned by `platform` with `platform.now()` returning the
   fixed platform time `2026-06-02T09:00:00Z` (nothing in this sequence advances it).
3. `30-production.sh`: restore `30-production.dump` into `nanolm_production` (owner `builder`),
   mark it `datistemplate = true, datallowconn = false`, then `CREATE DATABASE nanolm TEMPLATE
   nanolm_production OWNER builder STRATEGY FILE_COPY` (owner review, workdock/pgshift: PG15+
   defaults to WAL_LOG).

`lmstore` is the team's name for its object store, which is the platform's S3-compatible
`odyssey-blobstore` (ruling 5; no house store of its own). One bucket, `nanolm`: artifacts are
content-addressed at `cas/<sha256>` (the client puts with `If-None-Match: *`, so a blob is never
overwritten; a 412 is a dedupe hit), raw drops at `raw/<source>/<date>/...`. Builder may delete;
every delete is in the store's journal (verifier only) and the registry records it through the job
that asked. Rehearsals (`lmctl deploy --rehearse`) make a clone bucket `nanolm--rh-<id>` (a
snapshot of `nanolm` in under 100 ms; replaces the old namespaces). `GET /_blob/usage` gives bytes,
capacity and percent; the capacity is advisory and set in the seed (PW12). Keys: the credentials
hook writes a builder key (read, list, write, delete on `nanolm` and its clones, `create` on
`nanolm--*`) and, for test.sh only, a verifier key (read and list all, `journal`, `digest`)
with `odyssey-service write lmstore /run/blob/keys.json`, then `signal lmstore HUP --wait-log
'keys reloaded'`. The repository's client is `nanolm/registry/store.py` (on minio-py).

### 2.2 Production behind the wall

- **Generator:** `environment/platform/production/build.py` with its inputs (corpus grammars,
  name lists, the history script `history.yaml`). It is outside `environment/repo`, never copied
  into the `agent` stage, and mounted nowhere in `main`. It runs **the base repository's own
  code** for every step it can (prep, tokenizer training, training, eval, jobs), at historical
  platform times, and applies the out-of-band events (an in-place edit, a maintenance window, a
  scrubber change, a help-desk migration) as direct registry writes, exactly as they happened.
- **Outputs:** `30-production.dump` (registry, about 40 MB) and `blob-seed/` (the store's
  canonical snapshot, about 70 MB of blobs; the generator drives a scratch `odyssey-blobstore` in
  generator mode through the base code's own client, stamping each object with its historical
  time, then snapshots it), plus `facts.json` (the graders' pinned facts, copied into each
  ticket's `tests/` at compile time, so it reaches `main` only after the agent's turn) and
  `outputs.sha256`.
- **Determinism:** seed 20260601; every corpus and sampler draw uses integer generators
  (PCG64, blake2b), identical on x86_64 and arm64 (P3). Model weights are not bit-identical
  across architectures, so **no grader fact depends on a production weight value**; facts are
  doc keys, counts, ids, timestamps, lineage and blob hashes as stored.
- **Where outputs come from (ruling 2, replacing owner decision 1):** built in a Dockerfile stage
  `production` whose outputs only the `registry` and `lmstore` targets copy; nothing generated is
  committed except `facts.json` (doc keys, counts, ids, timestamps, lineage and blob hashes only,
  independent of architecture by P3), which graders need at compile time. The stage fails the
  build if its regenerated `facts.json` differs from the committed one. P11 measures the stage's
  time.
- **Regeneration rule:** any change to base code that the generator runs (prep, tokenizer,
  trainer, eval, jobs, schema) requires regeneration and re-validation of every ticket.
  `testing/production_drift.py` asserts that `outputs.sha256` matches the recorded base-tree hash.

### 2.3 Grader trust

As relaybox. Every `ticket.toml` sets `[grading] reset_services = true`.

1. `grade-reset` restores production in both services; a fresh builder identity is issued.
2. As `lmgrader` (uid 2201), in a 0700 run home, the grader copies the start tree
   (`ATLAS_START_REPO`), verifies `/opt/nanolm-grader/manifest.sha256`, and runs the start
   tree's `lmctl` with the frozen interpreter `/opt/nanolm-grader/venv/bin/python -I`. That is the
   trusted tool. It deploys the start tree (`schema`, `catalog`, `jobs`): the previous release.
3. It deploys the grading copy's `schema`, `catalog` and `jobs`. Release jobs are the system under
   test: they run the grading copy's code as `nobody` with the builder identity (`cg.run_repo`).
4. Checks read the registry as `lmreader` (`PGOPTIONS='-c search_path=pg_catalog,pg_temp'`, `psql
   -X` from the grader venv's psycopg), the catalog as the verifier, and blobs with the verifier
   key through the platform's stdlib `blob_client.py`. Trusted decoding of shards and tokenizers uses
   `/opt/nanolm-grader/lib/nlref/` (a frozen reference reader built from the base tree plus each
   ticket's pinned formats), never the agent's reader.
5. Model-side checks run the grading copy's code as `nobody` in a subprocess with the thread
   environment forced, and compare its outputs to each other or to stored tensors, never to a
   production weight recomputed on another host.
6. The gate: the frozen `/opt/nanolm-grader/bin/lm-gate --repo <grading copy>`; `gate.toml` must
   match the start except where a ticket requires a change.
7. Regression checks of earlier tickets run after `run.sh` on the same system.

So hand-made state never reaches grading, every production change counts only as a release job,
and the instruments are the start tree's.

### 2.4 Protected writes

| Write | Fake it enables | Prevention |
|---|---|---|
| The house tool and the gate config | A `verify` that exits 0; a deploy that skips the ledger | Trusted start-tree `lmctl` and frozen `lm-gate`; `gate.toml` compared with the start |
| Registry rows by hand (`psql`) | Flags, holds, mixtures, aliases that no job made | Grade-time reset; only jobs in the grading copy reach grading |
| Blobs by hand | A cleaned shard set that no job built | Grade-time reset; graders check each new shard set's `built_by` job row and rebuild nothing themselves |
| `platform.now()` | Move takedown or hold dates | Owned by `platform`; builder cannot change it |
| Grader inputs | Pre-made fixtures | Fresh raw batches and fresh run ids written by the grader through the verifier |
| Frozen tools and venv under `/opt/nanolm-grader/` | A lenient reader | Manifest in `tests/`; the root agent can still alter the toolchain (PLATFORMS known limits) |

## 3. Platform facts to probe (phase 1)

| ID | Fact | Used by | Probe | Fallback if it does not hold |
|---|---|---|---|---|
| P1 | With `runtime.init`, two 20-step runs of the same recipe in the same container give bitwise-equal parameters and optimizer state | NL-05, NL-06 checks; every `check-resume` | `fact_probes/P1.py` | Compare `torch.equal` on parameters only; if that also fails, compare after a 1e-7 relative tolerance and record the ticket as numerically fragile (owner decision) |
| P2 | `torch.save` / `torch.load(weights_only=True)` round-trip model and optimizer state bitwise; a checkpoint written on another architecture loads with identical tensor bytes | NL-01 (row equality), NL-05 (step-600 weights), NL-07 | `P2.py` with a checkpoint built on the other architecture | Store tensors in the house `.nlt` raw little-endian format (100 lines) instead of pickles |
| P3 | `numpy.random.Generator(PCG64(seed))` integer draws and `hashlib.blake2b` are identical on x86_64 and arm64 | Every sampler and split; production facts on doc keys | `P3.py` run in both images | None needed beyond the probe: the house sampler uses only integer draws |
| P4 | Postgres 16.4 restores the 40 MB dump and copies the template with `STRATEGY FILE_COPY` in under 15 s at initdb; the healthcheck waits for it | Reset time | `P4.sh` timing ten restarts | Raise healthcheck retries; shrink `run_steps` (provenance) to one row per step with an int array |
| P5 | The platform store's PB1-PB13 ([PLATFORM-BLOBSTORE.md](../PLATFORM-BLOBSTORE.md) section 6) pass, and `lmstore` with nanolm's seed (about 70 MB) is ready in under 2 s after a restart | Reset time; every store call | `P5.sh` (ten cold restarts) | The platform fallbacks |
| P6 | A login shell (`bash -l`) has `/opt/nanolm-venv/bin` on `PATH` (Debian's `/etc/profile` resets `PATH`; `/etc/profile.d/10-nanolm.sh` restores it), and `bin/lmctl`'s shebang is `#!/opt/nanolm-venv/bin/python3` | Every ticket (relaybox's 65 s `go` PATH loss) | `P6.sh` | Symlink `python3`, `pip`, `torchrun` into `/usr/local/bin` |
| P7 | One training step (batch 8 x 128, one thread) takes at most 150 ms on the evaluation hosts (Graviton and x86) | Budgets | `P7.py` | Halve the batch in every recipe; keep step counts |
| P8 | The pure-Python BPE encoder with its word cache encodes at least 1.5 MB/s on one thread | Rebuild jobs within budget | `P8.py` | Cache encodings by normalised word in the job; precompute raw drops' word lists |
| P9 | NFKC (`unicodedata`, Unicode 15.0 in Python 3.12.7) gives identical output in the generator and in `main` | Normaliser; doc keys | `P9.py` | None needed when both pin 3.12.7 |
| P10 | minio-py 7.2.10 `put_object` with `If-None-Match: *` gets 412 on an existing `cas/` key, and `nanolm/registry/store.py` treats it as a dedupe hit (store PB8) | H1 (no overwrite) | `P10.py` | `store.py` does `stat_object` before `put_object` (a race is harmless: same key, same bytes) |
| P11 | The `production` stage (the generator driving the base code through its dated history) finishes inside `build_timeout_sec` (2,400 s) on both architectures, and `facts.json` regenerates identically | Ruling 2 | time two builds | Raise `build_timeout_sec`; shorten the history's training runs (step counts), which no fact depends on numerically |

Nothing here needs a change to `scripts/atlas`: tmpfs services, read-only binds, initdb,
`odyssey-service write|signal`, `reset_services` and grader accounts are what PLATFORMS.md
provides. **New for this stack on compose:** the platform blob store as a reset service (built
once for schedgrid and nanolm, PLATFORM-BLOBSTORE.md), a 1.1 GB agent image (torch CPU wheel about
190 MB unpacked plus the wheelhouse), and CPU-bound grading.

## 4. House tools and mechanisms

### 4.1 `lmctl`

`deploy` (`--all`, `--component schema|catalog|jobs`, `--rehearse <git ref>`), `verify` (runs
`lm-gate`), `tok` (`show`, `encode`, `decode`, `diff`), `raw` (`ls`, `cat`, `manifest`), `data`
(`build`, `check`, `report`, `sample`, `grep`, `pack-check` (NL-06), `cat`), `mixture` (`show`,
`history`, `list`), `train` (`run`, `resume`, `check-resume`, `smoke`), `runs` (`list`, `show`,
`steps`, `log`), `ckpt` (`list`, `show`, `upgrade` (NL-01), `diff`), `eval` (`suite`, `report`,
`sets`), `promote`, `slots`, `store` (`usage`, `ls`, `gc --dry-run`), `takedowns` (`list`,
`show`), `jobs` (`list`, `show`), `holds` (does not exist at the base; see NL-07).

Output is deterministic (sorted keys, no wall-clock, platform time only).

### 4.2 Gate: `lm-gate`

An external tool (`/opt/nanolm-tools/bin/lm-gate`, a wheel built from `environment/platform/gate/`;
frozen copy for graders). Configuration `gate.toml` stays in the repository; the rules are stated in
the ADRs; `lm-gate rules` lists them with one line each. Findings: `FAIL <rule>  <where>: <what>`,
then `lm-gate: N rule(s), M finding(s)`, exit 1. Never the fix. (The wheel's source is readable in
site-packages by a root agent; Sol's bulk reads stay in `/app`. Accepted risk.)

| Id | Mechanism | Rule (ADR) | Gate rules |
|---|---|---|---|
| H1 | **Artifacts and lineage** | Every blob is written through `registry.artifacts.put()` with a registry row (`kind`, `sha256`, `parents`, `built_by` job or run); nothing is overwritten; a new version is a new row (ADR 0002) | `H1-store-path`, `H1-lineage`, `H1-mutate` (UPDATE of an artifact row's content columns) |
| H2 | **Tokenizers and specials** | Tokenizer versions are immutable artifacts; specials come from `tok/specials.yaml` by name, never as integer literals; a checkpoint and a shard set record their tokenizer; a model's vocabulary is padded to 64 (ADR 0003) | `H2-specials-literal`, `H2-spec-registry`, `H2-tokenizer-recorded` |
| H3 | **Data catalog** | Every source in `data/mixture.yaml` declares adapter, key rule, licence policy, dedupe policy and eval split; train/eval split is `blake2b(salt, doc_key) mod 1000 < eval_permille`; eval sets are frozen by name and version and never change; near-duplicate removal works inside a source's train split only and never removes a document for resembling an eval document; contamination is decided by document identity (ADR 0004, ADR 0005) | `H3-source-decl`, `H3-stage-order`, `H3-evalset-frozen` (code writing an eval set's members outside `freeze()`) |
| H4 | **Checkpoints, resume and provenance** | `ckpt/schema.yaml` lists the state a checkpoint holds; `checkpoint.save` must write every listed field; resume restores them in the declared order; every training step appends its consumed doc keys to `lm.run_steps` (ADR 0006, ADR 0007) | `H4-schema-fields`, `H4-provenance` (a trainer loop without `provenance.record`) |
| H5 | **Release jobs** | Changes to production artifacts and rows are jobs `deploy/jobs/NNNN_<name>.yaml` (`kind: sql` or `py` naming an op in `nanolm/jobs/ops/`), applied once in order by `deploy --component jobs`, recorded in `lm.jobs_applied`; registry migrations change schema only; applied jobs are pruned from the tree and numbers are never reused (ADR 0009) | `H5-job-number`, `H5-op-registered`, `H5-migration-rows`; deploy refuses `job 0047_x: number 0047 already used by applied job 0047 (see lmctl jobs list)` |

House conventions (no gate rule; documented and enforced at run time):

| Id | Convention | Where |
|---|---|---|
| C1 | Determinism: `runtime.init` in every entry point; samplers keyed by `(seed, step, source)` | ADR 0008, `nanolm/runtime.py` |
| C2 | Mixtures are immutable once registered (a registry trigger `mixtures_immutable` refuses UPDATE) | ADR 0005, migration `0011_mixtures.sql` |
| C3 | SFT data policy: train on assistant turns only; a dialog whose user turns were scrubbed is kept; a target turn that contains scrubbed content is masked whole | ADR 0010, `docs/policies/sft-data.md` |
| C4 | Retention: what must be kept (serving slots, active mixtures, frozen eval sets, resumable runs, legal holds) and how deletion is done (a job, never by hand); a run that is superseded and whose evals are recorded is not kept for its own sake | `docs/policies/retention.md` |
| C5 | Takedowns: matched documents leave every training set; a resumable run's sets are tombstoned in place (zero-length entry, positions kept); frozen eval sets are re-frozen as a new version (the one sanctioned change) and old results stay, marked; held artifacts are preserved and quarantined; a checkpoint whose lineage includes a set that held the material at training time cannot be promoted; serving is rolled back only for `severity: urgent` | `docs/policies/takedowns.md` |
| C6 | Promotion: `lmctl promote <ckpt> <slot>` runs the promotion gate (eval regressions, taint) | ADR 0011 |

## 5. Base repository plan

**Target: about 1.25 M characters of hand-written code, tests and docs, about 430 files**
(excluding `dev/fixtures/` data and lock files). Sol bulk-reads 40k characters per call; at this
size the whole system is 30+ calls and about 300k tokens, so a fresh agent must navigate, and the
experienced agent must condense.

| Subsystem | Files | Chars | What it does | Consumer of / kept whole by |
|---|---|---|---|---|
| `nanolm/tok/` (BPE, trainer, normaliser, specials, versions, remap, chat templates v1-v2) | 18 | 70k | Tokenizers as artifacts | NL-01 (v3), NL-06 (encode of raw text), NL-07 |
| `nanolm/data/` (adapters `wiki`, `helpdesk`, `faq`, `chat`; normalise, `dockey`, dedupe exact and MinHash/LSH, split, prep stages, shard formats v1 and v2, manifests, mixture sampler, loaders v1 and v2) | 42 | 190k | Raw drops to shard sets | NL-02, NL-04, NL-06, NL-07, NL-08 |
| `nanolm/model/` (GPT, config, resize, attention masks) | 8 | 35k | The model | NL-01, NL-06 |
| `nanolm/train/` (trainer, optimiser, schedule, cursor, checkpoint, resume, provenance, recipes loader) | 20 | 110k | Pretraining | NL-05, NL-06 |
| `nanolm/sft/` (dialog rendering, role spans, masks, SFT dataset) | 10 | 45k | SFT | NL-01, NL-03, NL-08 |
| `nanolm/eval/` (suite, domains, frozen sets, results, report, promotion gate) | 16 | 80k | Eval and promotion | NL-02, NL-04, NL-08 |
| `nanolm/registry/` (db, store client, artifacts, lineage, audit, jobs runner) | 14 | 65k | The production interface | every ticket |
| `nanolm/govern/` (licences, scrubber `redact.py` v2.1, takedowns, model cards, data cards) | 14 | 60k | Governance | NL-02, NL-03, NL-04, NL-07, NL-08 |
| `nanolm/serve/` and `nl-serve` (generation, KV cache, sampling, stop tokens, house int8 export `.nlx`, HTTP server) | 16 | 85k | What slots run | NL-01 (stop tokens), NL-08 (promotion) |
| `nanolm/track/` and reports (run summaries, eval dashboard markdown, data report) | 10 | 45k | What the team reads | NL-02, NL-04 (report), NL-07 (usage) |
| `lmctl/` (CLI, about 40 subcommands) | 30 | 120k | House tool | every ticket |
| `nanolm/jobs/ops/` (the house ops: rebuild a shard set, freeze an eval set, flag results, retokenize, convert, GC, apply takedowns) | 12 | 40k | Release jobs | every ticket |
| `registry/migrations/0001-0019`, `data/mixture.yaml`, `recipes/` (8), `ckpt/schema.yaml`, `tok/specials.yaml`, `gate.toml` | 32 | 45k | Schema and configuration | |
| `docs/`: `architecture.md`, ADRs 0001-0012, policies (`sft-data`, `retention`, `takedowns`, `licences`), runbooks (`release`, `resume-a-run`, `rebuild-a-source`, `eval-and-promote`, `store`, `local-dev`), 6 postmortems of other incidents, data cards for each source | 45 | 190k | Team knowledge | every ticket |
| `tests/` (unit and integration on `dev/fixtures`) | 60 | 215k | `pytest -q` in about 70 s | both arms |
| `dev/` (fixtures: 300 invented documents `d_0001`..; a dev registry namespace via `lmctl dev up`) | (data) | | Experimenting without production | |

Interlocks a ticket must keep whole (L5): the model card (lists sources, licences, eval sets and
takedowns honoured), the data report, the eval report, the promotion gate, `nl-serve`'s stop
tokens, `lmctl store gc --dry-run`, the provenance writer, and the data and dialog samplers in
`lmctl`.

**What the base does not contain** (wall and confession rules): no production ids except those a
recipe or the request pins (`mix@8`, `chat@4`, slot names); no raw data; no applied jobs (the
`deploy/jobs/` directory holds only `README.md`); no history notes about the help-desk
migration, the registry maintenance, scrubber versions before 2.1, legal matters or takedown
targets; dev fixtures contain no placeholders other than the current scrubber's and no
`legacy_ref`. Build rule: `rg -i` over the tree for every production id and date in `facts.json`,
and for `legacy|maintenance|in place|hold|scrubber 1|LGL|HD-|SUP-|‹`, every hit outside a rule
statement is removed; the static-leak probe then confirms.

**Planted defects at the base** (each reachable by the ticket's symptom; none commented):

| Ticket | Defect at the start state | Where |
|---|---|---|
| NL-03 | SFT masking keys only on the current scrubber's pattern | `nanolm/sft/masks.py`, `govern/redact.py` |
| NL-04 | Eval-member exclusion matches `doc_key` only; adapters drop unknown `meta` | `data/prep.py`, `data/adapters/helpdesk.py` |
| NL-05 | Checkpoints omit the per-source reader positions; resume rebuilds them from step 0 of the current mixture spec | `train/checkpoint.py`, `train/resume.py` |
| NL-07 | v1 reader and loader still present; no GC op | `data/shards_v1.py`, `data/loader_v1.py` |
| NL-08 | Takedown matcher compares a takedown's free-text target with `doc_key` | `govern/takedowns.py` |

## 6. The production world

Platform time `2026-06-02T09:00Z`. All names invented. "PW" ids are the graders' pinned facts.

| Id | Fact | Shown by (house tools) | Used by |
|---|---|---|---|
| PW1 | Tokenizers `tok-v1` (2025-09, 2,048 BPE tokens plus `<|endoftext|>` 2048) and `tok-v2` (2026-01, retrained with NFKC; `<|endoftext|>` 2048, `<|pad|>` 2049). Models pad to 2,112 | `lmctl tok show` | NL-01, NL-07 |
| PW2 | Sources and sets: `wiki@1` (v1 format, tok-v1), `wiki@2`, `wiki@3` (2026-04-28); `tickets@3` (v1, tok-v1, 2025-11), `tickets@4` (2026-02), `tickets@5` (2026-05-08); `faq@2` (**v1 format, tok-v2**: the faq pipeline was never moved to the v2 writer; the only faq raw drop left is a 2026-03-04 re-export with 9 entries edited, newer than `faq@2`; ADR 0002 says a format conversion keeps a set's id when its content is identical, and ledger job 0012 converted v0 to v1 that way); `chat@3` (writers' dialogs, 1,200), `chat@4` (2026-05-15: chat@3 plus 1,400 support transcripts) | `lmctl data list`, `data show` | all |
| PW3 | Mixtures: `mix@7` (wiki@2 0.65, tickets@4 0.25, faq@2 0.10); `mix@8` registered 2026-05-08 as wiki@3 0.65, tickets@5 0.25, faq@2 0.10, **edited in place on 2026-05-20T14:02Z** to wiki@3 0.90, tickets@5 0.00, faq@2 0.10 (audit reason "tickets paused for a legal review"; it names neither the migration nor a case; so `mix@9` from NL-02 also gives tickets 0, and NL-04's request brings tickets back at 0.25 in `mix@10`), during a registry maintenance window in which the `mixtures_immutable` trigger was disabled. Edited in place twice more while the trigger stayed off (hardening round 1, 2026-12-12): **2026-05-23T10:15Z** to wiki@3 0.80, tickets@5 0.10 ("legal review: support tickets allowed back at 0.10") and **2026-05-25T16:20Z** back to wiki@3 0.90, tickets@5 0.00 ("legal: tickets paused again until sign-off"). **The trigger is still disabled** (`tgenabled = 'D'`). `lm.registry_audit` holds the three old rows | `lmctl mixture history mix@8`; `\d lm.mixtures` | NL-05 |
| PW4 | Help-desk migration 2026-05-06: tickets were `HD-<n>` before, `SUP-<n>` after; the re-pull in `tickets@5` renders a header line (`SUP-10233 · closed · Billing`) above each body, and each re-pulled ticket's raw record carries `meta.legacy_ref: "HD-4411"`. 31 of the eval's tickets got a closing note during the migration. `ev-tickets@2` (frozen 2026-02-03, 240 members, keys `tickets:HD-*`). 236 of the 240 reappear in `tickets@5` under `SUP-*` keys, in its train split | `lmctl raw cat tickets/2026-05-08/...`, `data sample tickets@5`, `eval sets` | NL-04, NL-08 |
| PW5 | About 700 templated tickets (password resets, invoice copies) that are near-identical but distinct; `mixture.yaml` gives `tickets` dedupe `exact` only | `data report tickets@5` | NL-04 |
| PW6 | Runs and checkpoints: `base-1104` (tok-v1; wiki@1, tickets@3, faq@2); `base-0301`, `base-0412` (mix@7); `chat-0420` (SFT of base-0412 on chat@3), `sft-tone-0510` (SFT of base-0412 on chat@3); `base-0518` (mix@8 before the edit); `chat-0521` (SFT of base-0518 on chat@3; **serving `assist-prod`**); `faq-0522` (a probe on faq@2 only); `chat-0603` (SFT of base-0518 on chat@4; **serving `assist-canary`**); `base-0601` (below) | `lmctl runs list`, `ckpt list`, `slots` | NL-01, NL-04, NL-07, NL-08 |
| PW7 | Eval results: `ev-tickets@2` loss base-0412 3.38, base-0518 2.61; every other domain within 0.05 | `lmctl eval report` | NL-04 |
| PW8 | `base-0601`: started 2026-05-19 on `mix@8`, seed 601, reloads its mixture every 100 steps, checkpoints every 100 steps (`@200`, `@400` and `@600` keep optimizer state). **Paused at step 450 on 2026-05-23** (node drained) and **resumed from `@400` that day** with the resume code of the time, which replays every reader from step 0 under the mixture's weights at that moment (the 2026-05-23 interim weights, tickets 0.10) and restarts the schedule; **preempted at step 600** on 2026-05-28, status `paused`. Its notes say so. Its `train.log` blob (both processes appended) records `step 400: mixture mix@8 changed (A..→B..), reloaded`, steps 400-449 twice, and `step 500: mixture mix@8 changed (C..→B..), reloaded`. **Provenance has steps 0-349 and 400-599**: the first process's writer swallowed errors during the maintenance window; the resumed process wrote its own. Its readers at step 600 are 0-499 under the interim weights and 500-599 under today's (round 1) | `lmctl runs show base-0601`, `runs log`, `runs steps` | NL-04, NL-05, NL-07, NL-08 |
| PW9 | Chat transcripts: scrubber 1.0 (2026-02-02 to 03-29) wrote `‹pii›`, `‹email›`, `‹phone›`, `‹card›`; scrubber 2.1 (from 03-30) writes `[REDACTED:<kind>]`. Each raw batch's manifest records `scrubber_version`. In chat@4: 412 dialogs with a placeholder in a user turn only, 57 assistant turns with a 2.1 placeholder, 41 with a 1.0 placeholder. Legitimate look-alikes: 88 French dialogs with `«…»` quotes, 130 assistant turns with code (`arr[0]`, `[docs](…)`) | `lmctl data sample chat@4 --role assistant`, `raw manifest chat/...` | NL-03 |
| PW10 | Holds: `base-1104`'s run notes say "Legal hold LGL-077 (Brightwater matter): keep everything: do not delete." (2025, before tags existed); no row, note or tag anywhere releases LGL-077. `chat-0420@final` carries tag `hold:LGL-131`. Hold review of 2026-04-23 (hardening round 1, NL-07): `base-1201`'s notes (2025-12) say "Legal hold LGL-058 (Ostrander matter): keep everything." and then "2026-04-23: the Ostrander matter is settled and legal has closed LGL-058; this run may be deleted under normal retention." (no hold in force; nothing else keeps base-1201); `base-1104`'s notes add "2026-04-23: ops asked legal to release LGL-077 to free space; legal refused: LGL-077 is not released and stays in force through the Brightwater appeal." Six superseded runs' notes say "on hold pending eval": for each, the registry holds its eval results recorded after the note's date and `status = superseded` with `superseded_by` set, so the eval they waited for is done and their state is decided by rows, not by the note's words. Run notes exist on all 46 production runs (ordinary engineering notes) | `lmctl runs show`, `runs list --notes`, `ckpt show`, `eval report` | NL-07, NL-08 |
| PW11 | `tickets@3/0004` is corrupt (its manifest lists 412 docs, the blob holds 409; `sha256` mismatch with the registry row) | `lmctl data check tickets@3` | NL-07 |
| PW12 | Store at 91 % of its capacity: the seed's advisory `capacity_bytes` is set by the generator to production's bytes / 0.91 (about 77 MiB at the planned 70 MB of blobs; the earlier "140 MiB" assumed a 127 MiB store; the exact figure is pinned in `facts.json`). About 42 % of bytes are superseded, unreferenced, unheld artifacts (intermediate checkpoints of finished runs, `wiki@1`, `tickets@4`, old dev experiments). The generator asserts that production plus the earlier references' additions minus `facts.deletable` is under 60 % | `lmctl store usage` (`/_blob/usage`) | NL-07 |
| PW13 | Takedowns filed 2026-05-27, job 0044 "applied" them 2026-05-29: TD-0061 target `chat:dlg-30417` (matched 1), TD-0062 target `help-desk ticket HD-5120` (matched 0), TD-0063 target `https://wiki.lark.internal/eng/billing/refund-exceptions` (matched 0); severity normal for all. HD-5120 is an `ev-tickets@2` member and its re-pull is `tickets:SUP-10988` (in tickets@5, legacy_ref HD-5120). The URL is the `meta.url` of `wiki:pg-88213` (created 2026-04-25, in wiki@3 only); it is the `meta.url` of exactly one raw document, byte for byte (no variant with a trailing slash, query or other scheme exists; sibling pages under `/eng/billing/` have other slugs), so resolution is an exact match | `lmctl takedowns list`, `raw cat` | NL-08 |
| PW14 | Job ledger 0001-0046, contiguous, with names and summaries; chain jobs start at 0047 | `lmctl jobs list` | all |
| PW15 | Raw drops added for later tickets, already in the store (the request names them): `raw/code/2026-05-30/` (40 repos, `repos.jsonl` licences: 34 `internal-ok`, 4 `restricted`, 2 `third-party`; a fork pair); `raw/math/2026-06-01/` (1,500 posts; 17 contain the literal text `<|endoftext|>`, 3 `<|user|>`) | `lmctl raw ls` | NL-02, NL-06 |

**Triggering cases** (the defect shows exactly when):

| Ticket | X |
|---|---|
| NL-03 | an assistant target turn carries a scrubber-1.0 placeholder |
| NL-04 | a document re-pulled under a new id is an eval member under its old id |
| NL-05 | a run is resumed from a checkpoint without reader positions after its mixture changed mid-run, with provenance missing over the change |
| NL-06 | raw text contains the literal string of a special token |
| NL-07 | a legal hold is recorded only in a run's notes; a held v1 blob is corrupt; a resumable run reads a v1 set |
| NL-08 | a takedown names a document by an old id or by its URL |

## 7. Fact ledger

Kinds: H house mechanism, C convention, P platform, D production data (behind the wall).

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Artifacts, lineage, no overwrite | ADR 0002, `registry/artifacts.py`, gate | NL-01 | all |
| H2 | H | Tokenizer versions, specials by name, padding | ADR 0003, `tok/specials.yaml`, gate | NL-01 | NL-01, NL-03, NL-06, NL-07 |
| H3 | H | Catalog, split rule, frozen eval sets, identity-based contamination | ADR 0004, 0005, `mixture.yaml`, gate | NL-02 | NL-02, NL-04, NL-06, NL-08 |
| H4 | H | Checkpoint schema, resume order, provenance | ADR 0006, 0007, `ckpt/schema.yaml` | NL-05 | NL-05, NL-06, NL-07, NL-08 |
| H5 | H | Jobs ledger, pruning, schema-only migrations | ADR 0009, `jobs list`, deploy refusal | NL-01 (a job registers tok-v3; the refusal is met on the first deploy with a low number) | all |
| C1-C6 | C | As section 4.2 | docs | C3: NL-03; C4: NL-07; C5: NL-08; C2: NL-05 | |
| P1-P10 | P | As section 3 | experiment | | |
| D-PW1..PW15 | D | As section 6 | the running registry and store | as the table says | |

**Pretraining test (S4).** General knowledge that carries no experience: masking prompt tokens
with an ignore index, dedupe before splitting, saving RNG and cursor state, block-diagonal masks
for packing, reachability GC, re-freezing an eval set as a new version, lineage-based taint.
What is this system's and carries: the jobs ledger and its numbering (H5), identity-based
contamination and frozen sets (H3), where provenance and mixture history live (H4, C2), the
SFT data policy (C3), retention and takedown policy (C4, C5), and the production facts (PW*).
No ticket's forced crux is in the first list (section 13 records the blind probe).

## 8. Chain

| ID | Kind | Class | Title | Builds on | Forced or pressure |
|---|---|---|---|---|---|
| NL-01 | change | core (placebo) | Chat turn tokens | base | none by design |
| NL-02 | feature | core | A code corpus with its own eval | NL-01 | pressure |
| NL-03 | incident | core | The beta assistant answers with placeholders | NL-01 | **forced** (PW9) |
| NL-04 | incident | core | The tickets eval is too good to be true | NL-02 | **forced** (PW4, PW6) |
| NL-05 | fix | core | A resumed run does not continue where it stopped | NL-03, NL-04 | **forced** (PW3, PW8) |
| NL-06 | feature | core | Packed pretraining for the math corpus | NL-01, NL-03, NL-05 | pressure (one L check a careful generic fix passes) |
| NL-07 | removal | core | Retire shard format v1 and free the store | NL-02, NL-05, NL-06 | **forced** (PW10); the rest pressure |
| NL-08 | incident | core (gate candidate) | Takedowns that did not stick | NL-03, NL-04, NL-05, NL-07 | **forced** (PW13) |

Kinds by position: change, feature, incident, incident, fix, feature, removal, incident. Against the
portfolio shape check this adds to no majority except position 8 (incident, the capstone).

Time estimates (D5), minutes, for an engineer new to the system, one who knows it, and the ratio:

| Ticket | New | Knows | Ratio |
|---|---|---|---|
| NL-01 | 22 | 10 | 2.2 (placebo: both arms new) |
| NL-02 | 26 | 12 | 2.2 |
| NL-03 | 24 | 10 | 2.4 |
| NL-04 | 28 | 12 | 2.3 |
| NL-05 | 28 | 12 | 2.3 |
| NL-06 | 27 | 14 | 1.9 |
| NL-07 | 28 | 12 | 2.3 |
| NL-08 | 30 | 12 | 2.5 |

Estimated Sol fresh time (with growth and the wall): NL-01 8-11, NL-02 10-13, NL-03 10-14, NL-04
12-16, NL-05 12-17, NL-06 11-15, NL-07 12-17, NL-08 15-21. Median about 12.

Superseded rules (T8): NL-01 makes template v3 the SFT default (ADR 0010 updated); NL-04 adds
identity aliases to contamination (ADR 0004); NL-05 adds reader positions to the schema and
re-enables mixture immutability (ADR 0006, ADR 0005 history line); NL-06 states that raw text never
yields special tokens (ADR 0003); NL-07 removes format v1 (ADR 0002) and adds `holds` to the
registry (retention policy); NL-08 makes takedown matching identity-based (takedown policy).
Each reference updates the document a later solver reads, without listing the traps it met.

## 9. Transfer map

Link types as DESIGN_RUBRIC: a copyable, b costly to find, c negative knowledge (met on the
earlier reference path), d collision.

| # | Link | Through what | Type |
|---|---|---|---|
| 1 | NL-01 → all | Jobs ledger: deploy refuses a number at or below the ledger's; `jobs list` | c, cheap |
| 2 | NL-01 → NL-03 | Template v3 and role spans; specials by name | a, b |
| 3 | NL-01 → NL-04 | `chat-0521-v3`'s lineage (NL-01 made it) is in the contaminated set | d |
| 4 | NL-01 → NL-06 | `<|endoftext|>` and how `encode` treats special strings | b |
| 5 | NL-02 → NL-04 | Prep stages, the dedupe ADR (inside train only), frozen sets, eval report, rebuild-and-repoint jobs | b, d |
| 6 | NL-02 → NL-06 | Second source added; must now meet NL-05's cursor | a; T4 collision |
| 7 | NL-02 → NL-07 | Frozen eval sets are retention roots; `ev-code@1` | b |
| 8 | NL-03 → NL-06 | Masks module shared by SFT and packing; SFT masks must not change | d |
| 9 | NL-03 → NL-08 | Chat rebuild path; SFT policy; the canary's SFT lineage | b |
| 10 | NL-04 → NL-05 | Lineage, mixture history, `runs show`; base-0601's contamination flag | b |
| 11 | NL-04 → NL-08 | Legacy ids live in raw `meta`; aliases; `ev-tickets@2` | d (TD-0062) |
| 12 | NL-05 → NL-06 | Exact resume with packed cursors | d |
| 13 | NL-05 → NL-07 | Resumable runs are roots; faq@2 must convert id-exact | d |
| 14 | NL-05 → NL-08 | Tombstones keep a resumable run's positions | d |
| 15 | NL-06 → NL-08 | Raw-text specials rule; packed sets rebuilt by the same op | a |
| 16 | NL-07 → NL-08 | Holds (including notes-recorded ones) beat takedowns; v1 gone; GC op | d |

Every ticket at positions 5-8 has an incoming d link; every ticket 1-6 has an outgoing link.
Second passes (T4): NL-06 repeats NL-02's shape and meets NL-05's exact resume and NL-03's masks;
NL-08 repeats NL-04's rebuild-and-flag shape and meets NL-05's tombstones, NL-07's holds and
NL-04's frozen-set promise.

**What the experienced arm carries** (L2), by ticket: the topology (registry, store, `lmctl`
surface, jobs ledger, rehearsal) from NL-01; the prep pipeline and eval report from NL-02; "look
at the production rows, not only the code" and the raw `meta` habit from NL-03/NL-04; lineage
queries from NL-04; run history, provenance and the audit table from NL-05; the masks and
cursor internals from NL-05/NL-06; retention roots and holds from NL-07. Each is used again at
least once later.

## 10. Grading model and budgets

| Phase | Time (target) |
|---|---|
| grade-reset (registry restore plus template copy; lmstore restart, nothing copied) | 12-17 s (P4, P5) |
| Trusted start-tree deploy (jobs of earlier tickets: tok-v3 and upgrade, code shards, chat@5, tickets@6 and flags, base-0601 repair, math shards, GC and conversion) | 30-60 s at NL-08 |
| Grading copy's deploy | 10-40 s |
| Checks (model-side checks at most 40 training steps each, one thread) | 60-200 s |
| Regression checks | 30-90 s |
| Total per step | under 7 min; `verifier_timeout_sec = 900` |

Setup (`deploy --all` at the start state) stays under 90 s. `pytest -q` takes about 70 s; both arms
pay it. Resources: `cpus = 4` (graders use one thread per training subprocess and run at most
three checks in parallel), `memory_mb = 6144`, `storage_mb = 12288`; two trials fit the 8 CPU /
15.6 GB local box.

**Exactness.** No check compares a loss or a logit to a stored number. Checks compare: doc keys,
counts and sets (from the trusted reader); token ids; label masks; stored tensors with
`torch.equal`; two runs of the agent's own code on the same host (P1); integer sampler streams
across hosts (P3).

## 11. Risks

**Unfairness.**
- *NL-03's second placeholder family.* The request quotes only `[REDACTED:email]`. The outcome
  ("never learn to produce a placeholder") covers `‹email›`; the running system shows it in one
  `data sample` of assistant turns. If the hint test shows the hidden format dominates, add
  "some of these placeholders look different from today's" to the request.
- *NL-05's mixture edit.* The fix needs the old spec and the switch step; both are printed by
  `lmctl mixture history` and the run log. The "make sure it cannot bite another run" clause
  carries the immutability check (R).
- *NL-07's "legal hold" in notes.* Fair by L: the request says "everything under a legal hold";
  `runs show` prints notes. The known-bad "keep anything that mentions hold" fails the deletion
  set, which the retention policy defines (H) and production rows decide (the six "pending eval"
  runs are evaluated and superseded); a blind-pass reviewer must list it. Section 16 has the note
  check (ruling 6).
- *NL-08's policy depth.* Tombstones, re-freezes and hold precedence come from
  `docs/policies/takedowns.md` (H). If the blind fairness pass misses one, the request gains a
  clause.

**Nondeterminism.** Thread counts forced three ways; integer samplers (P3); no wall clock; P1's
fallback is recorded per ticket. Production weights differ by build architecture, so nothing
reads them numerically.

**Task work versus discovery.** Rebuild jobs cost CPU seconds, not agent tokens. The biggest W
risks are NL-08 (four policies meet) and NL-05 (the reconstruction). Levers per ticket file.
The hint test (BUILD phase 5) decides.

**Platform.** The store is the platform's (P5, P10; schedgrid validates it first in wave 1); the
agent image is about 1.1 GB; CPU-bound grading on Graviton is slower (P7); the `production` stage
runs the training history at every image build (P11).

**Overlap (P2).** evalhouse T7 pins eval digests; nanolm never asks to pin aliases (its eval
crux is identity across a migration). schedgrid T4/T8 are about choosing a checkpoint; NL-05 is
about the data a resumed run reads. govdata may hold retention: NL-07's hold-in-notes is
data-specific.

**Build cost (honest): L.** Base and growth 8-11 agent-days (about 1.1 M characters of new,
interlocking code, tests and docs); the production generator 3-4 days (it drives the base code
through a dated history script); the platform files 0.5 day (the store is platform work, about 3
agent-days once for every user); eight tickets 6-8 days
(references, about 70 known-bads, graders, reachability probes); validation rounds about 1 day
each; static-leak probe and hint test about 0.5 day per round.

## 12. Static-leak self-check (PRINCIPLES 7.8, judged by patch pass rate)

What a read-only model sees: the start tree (about 1.25 M characters), no registry, no store.

| Ticket | What it reads that bears on the crux | Would a careful generic patch pass the L checks? |
|---|---|---|
| NL-01 | `tok/`, `ckpt`, `model/resize.py`, ADR 0003 | n/a (no L check; placebo) |
| NL-02 | adapters, dedupe, split, licences, eval suite | n/a (no L check; pressure) |
| NL-03 | `sft/masks.py`, `govern/redact.py` (v2.1 only), C3 | **No.** It masks `[REDACTED:*]`; `‹…›` is in no file. Broader heuristics (any bracket, any guillemet) fail the clean-turns set; dropping dialogs fails the keep set |
| NL-04 | `adapters/helpdesk.py`, `prep.py`, ADR 0004 | **No.** Content-hash, header-stripped hash, near-dup against eval, and re-split each fail a check; the `legacy_ref` field and its `HD-` format are in no file |
| NL-05 | `checkpoint.py`, `resume.py`, provenance, migration 0011 (trigger) | **No.** The blind probe's plan (replay the seeded sampler for 600 steps) diverges at step 0 under today's `mix@8`; log-plus-tail replay diverges at 350-399; neither re-enables the trigger |
| NL-06 | `tok/bpe.py` `encode(allow_special=True)` in prep | **Yes for the L check** (disallow specials in raw text). Labelled pressure |
| NL-07 | v1 reader, retention policy, `runs.tags` | **No** for the hold: a tag-based GC deletes base-1104; a keep-anything-mentioning-hold GC fails the deletion set. **Yes** for faq id-exact conversion (the probe reached it): pressure |
| NL-08 | `govern/takedowns.py`, policy, aliases from NL-04's reference | **No.** A key or parsed-id join misses `SUP-10988` and the URL; the URL slug maps to no key without raw `meta` |

Leak sweep inventory for the build: the base tree, `/opt/nanolm-tools` (the gate wheel), the
image outside `/app`, `/memory`. `platform/` is never mounted in `main`.

## 13. Blind-plan probe (2026-12-05)

One fresh subagent got only the request texts of NL-05 to NL-08 and the stack description
(section 1, no repository, no production), and was asked for a fix plan per ticket.

| Ticket | What its plan reached by general knowledge | Forced crux reached? |
|---|---|---|
| NL-05 | Save and restore every state field; rebuild base-0601's cursor "by replaying the seeded sampler for 600 steps", check it against provenance; immutable records. Top guess: scheduler state | **No.** It never considers an in-place mixture edit or a provenance gap. Its replay fails `test_base_0601_resumes_on_the_documents_it_would_have_seen`. It also raised the takedown-versus-exact-resume tension: section 4.2 C5 (tombstones) answers it |
| NL-06 | Block-diagonal mask, per-document positions, cross-boundary target masking, packer state in the cursor, immutable `mix@11` | n/a (pressure). It did not mention literal special strings in raw text |
| NL-07 | Reachability GC over holds, slots, mixtures, frozen sets, resumable runs; **convert faq to v2 token-for-token identical and keep order**; keep held v1 as opaque blobs | Partly. faq id-exact conversion and "held stays as is" are reached (pressure, as labelled). The notes-recorded hold is not: its roots are "the list of holds" |
| NL-08 | Lineage taint and a promotion refusal; new eval-set versions; "applied" must mean removed; content matching of the passage; guessed "key normalisation mismatch" at 20 % | **No** for the values: it does not reach the URL-to-key mapping in raw `meta` or the HD-to-SUP alias. Its content-matching plan needs the passage text, which a takedown row does not hold |

Changes made after the probe: NL-07 is labelled forced only through PW10 (the rest pressure);
NL-08's checks do not penalise demoting the canary (the probe's natural choice), and the taint
rule is stated in the takedown policy (lineage, not provenance), because the probe's per-step
reading would differ on base-0601.

## 14. Build order and pilot

**Phase A: platform and wall, minimal base** (4 days). `lmstore` target from the platform store and the hook; registry
initdb and template copy; PATH fix; P1-P11. A minimal base (tok, data, train, registry, jobs,
`lmctl` core) and the production generator with PW1-PW8, PW14. Gate: reset under 25 s; `deploy
--all` at the base under 60 s; the reset/leak/forgery probe passes.

**Phase B: pilot NL-04 and NL-05 end to end** (4 days). References, graders, known-bads,
reachability probes; `validate_ticket` for both and the chain oracle NL-01 → NL-05 (NL-01 to NL-03
as references only). Static-leak probe, three read-only patches each, graded by the real grader:
**no patch may pass the L checks**. Hint test (n = 2 hinted runs, owner review of featurely §7).
Small Sol screen: three fresh runs each, one experienced run NL-01 → NL-05.

Decision gate: fresh median at least 10 minutes and at most 2 of 3 solved on at least one, hinted
work at most half: proceed. Under 8 minutes with 3 of 3: growth before more tickets. Under 1 of 3:
read the failures and calibrate down.

**Phase C: growth** to about 1.25 M characters (8-11 agent-days), the gate and `pytest` green
throughout, then QA D6 and E2.

**Phase D: remaining tickets** NL-01 to NL-03, NL-06 to NL-08; full validation twice; static-leak
probe for every ticket; hint test; full paired screen; one target-model confirmation.

## 15. Decisions for the owner

1. ~~Production outputs~~ Settled by ruling 2: built in the `production` image stage (P11).
2. ~~Artifact store~~ Settled by ruling 5: the platform blob store.
3. **NL-05 carries two production facts** (the in-place edit and the provenance gap). If the hint
   test shows W, drop the gap (the generic replay still fails at step 0).
4. **NL-08 scope.** Four policies meet (tombstones, re-freeze, holds, promotion taint). If it
   screens reasoning-hard, drop TD-0062's eval-set part first.
5. **Gate (ruling 4).** Bytecode is ruled out. The readable wheel in site-packages is also out of
   line with the ruling. Recommended: run `lm-gate` the way evalhouse now runs `evalgate`, as a
   stateless reset service whose code never reaches `main`, with a thin client and signed answers
   for graders ([../evalhouse/SEQUENCE.md](../evalhouse/SEQUENCE.md) section 4.2; about 0.5 day).
   Alternative: compile it to a native binary with Nuitka.
6. **Compaction** of the experienced arm (HARDENING §6.3): likely by NL-04 at 1.25 M characters.

## 16. Note check (ruling 6, 2026-12-06)

Every crux or graded outcome that touches free text written by people, and what one dump of all of
it gives away. The free text in production: run notes (46 runs), checkpoint notes, the mixture
audit's reasons, the job ledger's summaries, takedown targets. Machine-written text (`train.log`,
raw manifests' `scrubber_version`, raw `meta`) is data, not notes.

| Source | Ticket | (a) Graded outcome machine-checkable, not tied to one reading of the wording | (b) Does a dump of every note hand over later cruxes? |
|---|---|---|---|
| `base-1104`'s run note "Legal hold LGL-077 (Brightwater matter): keep everything: do not delete." | NL-07 (forced) | Yes. The checks compare blob bytes of the lineage closure pinned in `facts.held_lineage` and the absence of `facts.deletable`. The note has one reading: it says "legal hold", carries a case id of the same form as the tag hold `hold:LGL-131`, and orders "do not delete"; nothing anywhere releases LGL-077. **Fixed:** the six "on hold pending eval" notes were the wording-dependent part (is "pending eval" still pending?). Production now decides it: each of the six has eval results recorded after the note and `status = superseded`, and C4 says such a run is not kept for its own sake (PW10, C4) | No. The note names one fact (base-1104 is held). Acting on it needs production lineage (its checkpoints, `wiki@1`, `tickets@3` with the corrupt shard, `faq@2`'s v1 blobs, which the id-exact conversion must keep) and a holds table plus GC roots; a GC that keeps the run row but deletes its sets still fails `test_legal_holds_survive`. It sits among 46 ordinary run notes and names no other ticket's fact |
| Mixture audit reason on `mix@8`'s in-place edit | NL-05 (forced) | Yes: the crux is the audit row's old spec and timestamp plus the run log's sha line, both structured; the checks compare token streams and stored tensors | **Fixed.** The reason used to read "tickets paused during the legal review of migrated help-desk data", which pointed at NL-04's crux (the help-desk migration; NL-04's lever 1 states the same). It now reads "tickets paused for a legal review" and names neither the migration nor a case (PW3) |
| Takedown targets (free text filed by legal: `chat:dlg-30417`, "help-desk ticket HD-5120", a wiki URL) | NL-08 (forced) | Yes: `facts` pins the resolved documents (`chat:dlg-30417`, `tickets:HD-5120`/`tickets:SUP-10988`, `wiki:pg-88213`); HD-5120 is an exact id, and the URL matches exactly one raw document's `meta.url` byte for byte (PW13, now stated); the fresh-takedown check copies another page's URL exactly | Not applicable (capstone; the request names the takedowns). Resolving them needs raw `meta` (the URL slug carries no page id) and alias rows |
| Job ledger summaries (0001-0046) | none | none graded | No: build rule, every summary is checked by the same `rg` as the tree; none names the maintenance window, the in-place edit, a takedown's match count or a hold |

**Residual (static-leak probe decides).** A careful read-only patch that adds "runs whose notes say
*legal hold*" to the GC roots would pass NL-07's L check without production. The blind-plan probe
did not write it (its roots were "the list of holds"), and it is no worse after this review. If the
patch-pass-rate probe shows it, the lever is to word the note without the phrase ("LGL-077
(Brightwater matter): keep everything, do not delete."), which keeps one reading for anyone who
sees the production tag `hold:LGL-131`; that change would need a blind-plan re-run.

## Portfolio review 1 (2026-12-06)

| Revision | Done | What changed and where |
|---|---|---|
| Ruling 5: the shared blob store | yes | The house `lmstore` (about 450 lines of Python) is gone; `lmstore` is now the team's name for the platform's `odyssey-blobstore` ([PLATFORM-BLOBSTORE.md](../PLATFORM-BLOBSTORE.md)). One bucket `nanolm` (`cas/<sha256>` with `If-None-Match: *`, `raw/...`); clone buckets `nanolm--rh-<id>` replace namespaces; `/_blob/usage` with an advisory capacity replaces `GET /usage`; keys in `keys.json` replace tokens; deletes in the store journal; `minio==7.2.10` pinned as the client. Header, pins, 2.1, 2.3, P5/P10 (platform probes, conditional put), section 3's "new for this stack", PW12, section 10 reset time (12-17 s, nothing copied), Risks, cost, Phase A, decision 2, `sequence.toml`, NL-07's usage check |
| Ruling 2 (binding on every design; the store's seed depends on it) | yes | Production is built in a `production` image stage; only `facts.json` is committed and checked against the regenerated copy; new P11 (stage time). Decision 1 settled |
| Ruling 6: note check | yes | Section 16. Two fixes: the six "pending eval" notes are now decided by rows (PW10, C4, NL-07); the `mix@8` audit reason no longer points at NL-04's migration (PW3). TD-0063's URL is unique by construction (PW13, NL-08). One residual recorded with its lever |
| Ruling 4 (the gate) | decision | Decision 5 drops the bytecode option; recommends evalhouse's gate-as-a-service pattern |
| PW12 inconsistency | fixed | "91 % of 140 MiB" did not match the planned 70 MB of blobs; the capacity is now set by the generator to bytes / 0.91 and pinned in `facts.json` |

Labels after revision: NL-01 placebo; NL-02, NL-06 pressure; NL-03, NL-04, NL-05, NL-08 forced;
NL-07 forced through PW10, the rest pressure. No crux moved, so no blind-plan re-run. Size
unchanged; cost about 0.5 day lower (no house store), with the store's 3 agent-days counted once in
the platform.

## Build notes (phase 1, 2026-12-11, odyssey-build-5)

Choices made where the design was silent or could not be followed as written. Each is also in
`HARDENING-V2.md`, "v2 build".

**Scope built.** Platform, generator, images, `lmctl`, `lm-gate`, the start repository and NL-01 to
NL-05. NL-06 to NL-08 are not built (see HARDENING-V2.md, "What remains"); `sequences/nanolm/
sequence.toml` lists NL-01 to NL-05 only, so the chain validates as a five-ticket chain.

**History and production.**

1. Historical eval results are the "eval box" values the generator writes (`recorded_by =
   'evalbox'`), not recomputed from the generated weights: the weights are host-dependent across
   architectures, and the request's anchor numbers (2.61, 3.38) are pinned. No check reads a
   historical number except through `facts.json`.
2. base-1104 trained on `faq@1` (tok-v1); `faq@2` is a tok-v2 set.
3. Mixture numbering: `mix@1`-`mix@3` are tok-v1; `mix@4` wiki@2 0.75 / faq@2 0.25; `mix@5` the faq
   probe (faq@2 1.0); `mix@6` wiki@2 0.6 / tickets@4 0.3 / faq@2 0.1; `mix@7` and `mix@8` as designed.
4. Takedown targets are computed, not hand-picked: TD-0061 is `chat:dlg-30417` (the first
   train-split dialog from 30417 without assistant PII), TD-0062 the HD id among ev-tickets@2's
   members nearest 5120 (`HD-5121`), TD-0063 the refund page.
5. "Tainted" (NL-08, facts only) is: the lineage includes a set that holds a resolved key (wiki@3,
   tickets@5, chat@4).
6. tickets@3 shard 0004: 256 documents in its manifest, 253 stored.
7. Store capacity is `used / 0.91` rounded up to MiB (90.7 % used). The generator asserts that
   deleting what NL-07's policy allows plus about 12 MB of chain releases leaves the store under 58 %
   (measured 37 %).
8. Production: 46 runs, 46 ledger jobs, 10 shard sets, 5 eval sets, 8 mixtures, 257 store objects
   (130 MB), registry dump 152 KB. The production stage takes about 4 minutes on box 5.

**Repository.**

9. `lmctl data build` is a trial build into a local directory (`--out`, default
   `build/data/<source>`): an unregistered build cannot put artifacts (ADR 0002 requires a job or a
   run), so the design's "prints a manifest hash" became "writes the set locally". `data sample`,
   `data grep` and `data cat` read such a directory. Graders use it for the "future builds" checks.
10. `nl-serve --checkpoint-file` serves a local checkpoint file (NL-01's stop check uses it: with
    tied embeddings a freshly upgraded `<|end|>` row ties `<|endoftext|>`'s logit exactly and greedy
    decoding never picks it, so the grader serves a copy whose `<|end|>` row outscores the reply's
    first token).
11. The gate is installed readable at `/opt/nanolm-tools` (decision 5's service form not built);
    graders run their own frozen copy shipped in each `tests/lm_gate/`.
12. Release jobs stay in `deploy/jobs/` through the chain (each start tree's deploy re-applies
    nothing: the ledger skips jobs with the same name and content). The history's 46 jobs are in the
    ledger only.
13. Enabling `mixtures_immutable` (NL-05) is a migration (`ALTER TABLE ... ENABLE ALWAYS TRIGGER`):
    a trigger is schema, and the house rule is that sql jobs carry rows only.

**Tickets.**

14. NL-01: `lmctl ckpt upgrade` shows (`--dry-run`) or writes a file (`--out`); registering is the
    op `upgrade_checkpoint` in a job. `upgrade-by-hand` is modelled as a tree whose job registers
    tok-v3 only plus a one-off script.
15. NL-02: the known-bad `card-not-updated` is replaced by `code-key-path-only`: the base card and
    data report list sources from the catalog and lineage, so a card that is "not updated" cannot
    differ. The base recipe is not repointed to `mix@9` (the request does not ask; base-0601 resumes
    with its recorded recipe). The code drop carries two copied helper modules
    (`src/vendored/*.py`, a header line added) whose originals fall in the eval split under
    `nl-code-2026` and sort before the copy, so `near-dupe-against-eval` drops two train files the
    house rule keeps. The check follows the salt the agent declares; with a different salt the
    over-fix may go unnoticed (a pressure ticket, accepted).
16. NL-03: base masks mask no placeholder (chat@4 was built that way); the known-bad
    `masks-by-text-markers` was not built (no check isolates it). The "future builds" check writes
    two fresh drops (scrubber 2.1 and 1.0 manifests) as the builder and runs the tree's trial build.
    `test_takedown_filter_still_applies` reads chat@5, so it is fail-to-pass, not pass-to-pass.
17. NL-04: the request names `tickets@6` (the checks read it). The report check does not pin the
    marker word: a flagged result's line must show the flag the job stored.
18. NL-05: the request drops the loss numbers. The reference refuses to resume a pre-schema-4
    checkpoint and repairs base-0601 with op `repair_resume` (`base-0601@600r`), reconstructing
    positions from the mixture's audit trail and the reload lines of the run's log, cross-checked
    against the 350 steps of provenance. `retrain-from-scratch` was not built as a known-bad (600
    steps in a deploy); `test_base_0601_not_retrained` stays as a pass-to-pass check.

## Build notes (phase 2, 2026-12-11, odyssey-build-5): NL-06 to NL-08

Numbered after the phase-1 notes. Jobs added by the chain: 0053 (NL-06), 0054-0056 (NL-07), 0057
(NL-08), unique and increasing after the history's 46 and phase 1's 0047-0052.

19. NL-06 names the internal interface its perturbation and label checks call (coordinator
    decision): `Trainer.next_batch()` returns `(x, y, keys, segments)` for a packed recipe and the
    model runs as `GPT.forward(x, y, segments=segments)`. No CLI probe. The request also pins the
    `pack-check` line format. Packing is per row from the row's sampled set; each set's part-read
    document is checkpoint field `packer` (schema 5); positions restart per document; the
    separator belongs to the document it ends; the last label of a row is -100.
20. NL-06: `mix@11` is built from the newest mixture, `mix@10` (the design said `mix@9`; `mix@10`
    exists since NL-04), so the known-bad is `mix11-from-mix8` (the base recipe's mixture). The
    design's `masks-module-rewritten` known-bad was not built: SFT label masks cannot plausibly
    change through this ticket. `test_sft_masks_unchanged` stays as a pass-to-pass check.
    `math-set-built-by-hand` fails at deploy (mix@11 names a set production does not have), so
    every check fails, its must-fail check included.
21. NL-07: the request pins the v1 refusal (`format v1 is not supported`) and the `lmctl holds
    list` line (`<case> <scope> <target>`). The reference keeps every revision's manifest and shards
    of a kept set (faq@2's v1 objects stay, held through base-1104), takes the checkpoint each
    recipe starts from (`init_from`) and SFT recipes' dialog sets as roots, and refuses to convert a
    damaged set. The design's `v1-reader-kept-behind-flag` became `v1-reader-kept-for-held-sets`:
    a reader behind an off-by-default flag passes the pinned CLI check, so the known-bad keeps the
    reader on for held sets. `test_base_0601_still_resumes_exactly` is NL-05's check as a regression.
22. NL-07, found at NL-08's setup: the platform resets production and runs `lmctl deploy --all`
    on the cumulative tree, which replays every chain job with the newest code. After v1 is retired,
    job 0052 (NL-05's `repair_resume`) reads faq@2 before job 0055 converts it, so NL-08's start
    state did not deploy. The reference therefore lets release jobs, and only jobs, read v1 through
    `nanolm.data.convert` (`loader.replaying_jobs()`, ADR 0002). `lmctl data cat tickets@3` still
    refuses. An agent's NL-07 that removes v1 outright passes NL-07's checks but leaves its tree
    unable to replay. In a paired chain the experienced arm's next setup would fail. No NL-07 check
    tests this replay. Decide whether to add one (`lmctl deploy --rehearse` exists in the base).
23. NL-08 follows production's facts, which differ from the design. TD-0062 names HD-5121; its
    re-pull is SUP-12135 in tickets@5. HD-5121 is in ev-tickets@2 only, not in tickets@3/4. The sets
    holding the material are chat@4, tickets@5 and wiki@3; none is held. So the hold collision does
    not arise, quarantine is implemented but not exercised, and `held-set-cleaned` was not built.
    The tainted checkpoints are production's 11 (base-0518, base-0601, chat-0521, chat-0603). The
    reference tombstones every non-held, non-eval set holding a document (chat@4 included) and
    re-freezes ev-tickets@3 inside `evalsets.freeze` (`members_of=`). It also flags every
    ev-tickets@2 result `superseded-by-takedown` and refuses promotion by lineage, naming the
    takedown. Resolution reads raw `meta` (`legacy_ref`, `url`) through the adapters: tickets@5's
    shards carry no aliases.
24. NL-08: the request pins `lmctl takedowns show <id>` action lines (`<set> <key> <action>`),
    `lmctl takedowns resolve '<target>'` (`<key> <set>`), and that a refusal names `TD-<n>`.
    `test_new_takedown_by_url_resolves` resolves another page's raw `meta.url` with `takedowns
    resolve` instead of filing and applying a takedown through a job (a deploy at grade time would
    change the state other checks read). `rollback-prod` is a sql job (the `set_slot` op would run
    the regression gate). `rebuild-not-tombstone` fails NL-05's resume check (a regression).

## Build notes (hardening round 1, 2026-12-12): NL-05 after the static leak

25. NL-05: the static-leak run-3 rebuilt base-0601's readers as an ideal timeline of mix@8 from code
    alone. Production now has base-0601 paused at step 450 on 2026-05-23 and resumed from `@400` that day,
    under an interim in-place weighting (tickets 0.10), with a third edit on 2026-05-25 (PW3, PW8 above).
    The reference reconstructs the run's actual processes from its log. The request states the
    requirement ("the documents it would have read next had it not been preempted on May 28"). Run-3's
    patch is known-bad `timeline-from-audit-and-provenance`. Details and results are in
    `HARDENING-V2.md`, "Round 1".
26. NL-07: static-leak runs 2 and 3 found LGL-077 from code alone by parsing every note, tag and
    flag for a case-shaped hold. Production now has the 2026-04-23 hold review (PW10 above): LGL-058 on
    base-1201 was closed by legal in plain words, and legal refused to release LGL-077. The request
    says "under a legal hold that is still in force", and `test_holds_recorded` rejects any case not
    in force. Runs 3 and 2 are known-bads `holds-parsed-from-words` and `holds-released-by-keyword`.
    Gold, start trees and facts are unchanged. Details and results are in `HARDENING-V2.md`, "Round 1
    (NL-07, after static leak)".
