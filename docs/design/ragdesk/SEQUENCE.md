# ragdesk

<!-- sequence: ragdesk | ticket prefix: RD | tool: ragctl -->

Status: design for the owner's review, 2026-12-06. Nothing is built. Written to the version 2 rules
(HARDENING.md §7, PRINCIPLES §6-7 as amended, the owner's review of the v2 designs, and the
relaybox v2 pilot lesson that generic over-fixes taken from the ADRs pass read-only).

| | |
|---|---|
| Sequence id | `ragdesk` |
| Ticket prefix | `RD` |
| Tool | `ragctl` |
| Domain | ML systems (portfolio #13) |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)) |
| Services (reset every step) | `db` (Postgres 17 with pgvector 0.8; production PGDATA generated in the image's build stage and copied into tmpfs at start), `modelhost` (stub embedder and stub answer model, platform-owned, behaviour unreadable from main), `helpdeck` (a help-center vendor's API, platform-owned peer), `edge` (our public edge: forwards our hosts and customer domains to the API, stands in for one customer's self-hosted system) |
| App processes (in main, built from the repository) | `ragdesk-api` (Fastify, public and admin HTTP), `ragdesk-worker` (ingest, connector sync, reindex and automation jobs on a Postgres job queue), `ragdesk-console` (operator API used by `ragctl` and the support team), `ragdesk-widget-server`, `ragdesk-slackbot` |
| Language | TypeScript 5.9 on Node 24 (pnpm workspace); SQL migrations |
| Time budget | 1800 s per ticket |

A retrieval-augmented answer service for a customer-support SaaS. Tenants put documents into
collections (uploads, a web crawler, vendor help centers); the worker splits them into chunks,
embeds each chunk through the model host, and stores the vectors in pgvector. A question goes
through retrieval (tenant-scoped, exact or HNSW by scope size), a prompt from a versioned
registry, the model host's answer model, a citation resolver that turns the model's quotes into
spans of the original text, and a response cache. Answers reach customers through the public
API, an embeddable widget and a Slack bot; operators work through the console and `ragctl`.

The chain fixes citation offsets, adds a help-center connector, makes answers grounded (an answer
without a resolvable citation is not shown), recovers retrieval quality after a re-index, adds
hybrid retrieval with an index epoch in the cache key, retires the legacy keyword endpoint, adds
an MSP partner's runbook connector with explicit cross-tenant grants, and ends with one tenant
seeing another's content because of a tenant clone made in production months ago.

## 0. Summary for the owner

- **The wall.** Production is a Postgres data directory (corpus of about 61k chunks over
  24 tenants, eval sets and their history, index settings, prompt pins, cache, automations, the
  ops ledger, request log, console audit and support notes) generated inside the `db` image's
  build stage on the target image (portfolio ruling 2; never committed) and copied into the `db`
  tmpfs at every start. The model host, the help-center vendor and the edge are platform services
  built from `environment/platform/`, which `main` never mounts. Nothing in `environment/repo` describes a
  production row, a model quirk or a vendor quirk. No change to `scripts/atlas` is required.
- **Stubs.** Both models are pure functions of their request (no sampling, no clock), so every
  answer and vector is reproducible. Their implementation lives only in the `modelhost` image;
  the agent sees an HTTP API and a vendor-style model card that states the contract, not the
  quirks. Every eval check is behavioural: questions through the system's own API, judged on
  which documents are retrieved, whether a citation's span equals its quote, and whether a
  question the corpus cannot answer comes back `no_answer`.
- **Forced and pressure, honestly** (after portfolio review 1). Forced by a production value or
  peer behaviour: RD-04 (a slice of the corpus silently embedded by the wrong model, plus a
  contracted tenant whose vectors must not change), RD-06 (which customer automations reach us: one
  through a customer domain on our edge, outside the request log's window; one calling a customer's
  own self-hosted ragdesk at the same path), RD-07 (who a `*` runbook reaches: HelpDeck's current
  managed list against a stale row in our partner table), RD-08 (which documents in a shared
  collection belong to which tenant, from an import batch and a support note; ruling 6 check in
  RD-08). Forced-conditional, decided by the patch test: RD-03 (the answer model's quote
  transformations on one tenant's documents), RD-02 (the vendor API, forced but cheap). Pressure:
  RD-05. Placebo: RD-01.
- **Size.** About 1.3M characters of real TypeScript, SQL, tests and docs (section 4). Build cost L.
- **Blind-plan probe** (section 12): from request texts alone, no forced crux was reached; RD-08's shared-documents shape was guessed at medium (expected, not counted), its attribution was not. Rerun on the revised RD-06 and RD-07 (section 12.2).

## 1. Stack and pins

| Item | Pin | Where |
|---|---|---|
| Node.js | 24.23.0, `node:24.23.0-bookworm` by digest (workdock's) | `main` image; `engines.node >=24 <25` |
| pnpm | 9.15.9 via corepack, `COREPACK_HOME=/opt/corepack`, store `/opt/pnpm-store`, offline | image |
| TypeScript | 5.9.3 (`NodeNext`, `tsc -b`) | lockfile |
| Fastify | 5.x, exact version in lockfile | lockfile |
| `pg` (node-postgres) | 8.23.1 | lockfile |
| `pgvector` (npm, vector serialisation) | 0.2.x, exact in lockfile | lockfile |
| Test runner | `vitest` 3.x, exact in lockfile | lockfile |
| Postgres | 17.x with pgvector **0.8.1**: `pgvector/pgvector:0.8.1-pg17` by digest (digest recorded in phase 1, P1) | `db` image |
| Model host | Go 1.24 static binary on `alpine:3.21` by digest, source in `environment/platform/modelhost/` | `modelhost` image |
| Help-center vendor | Go 1.24 static binary on `alpine:3.21`, source and data in `environment/platform/helpdeck/` | `helpdeck` image |
| Grader venv | Python 3.12, pytest, `psycopg[binary]` 3.2, `httpx`; `/opt/atlas-grader` | `main` image |

Login-shell PATH: Debian's `/etc/profile` resets `PATH`. `node`, `pnpm` and `corepack` are
linked into `/usr/local/bin`, `/etc/profile.d/10-node.sh` exports `COREPACK_HOME` and
`PNPM_HOME`, and `bin/ragctl` (a bash shim running `node tools/ragctl/dist/main.js`, rebuilt by
`tsc -b` when stale) never relies on an inherited `PATH`. P10 checks this in a login shell. This
removes the relaybox "find the toolchain" experience gain, which measured the harness, not the
system.

Offline: `pnpm install --offline --frozen-lockfile` from the image store; no registry, no model
download. The embedder and the answer model need no weights.

## 2. The platform

### 2.1 Services

| Service | Image | State | Reset | Network |
|---|---|---|---|---|
| `db` | `environment/platform/db/Dockerfile`, multi-stage (section 2.4): a `seed` stage on the pinned pgvector digest generates `/opt/pgdata-production/` (a stopped PGDATA); the final stage, the same digest, copies it in with an `initdb`-free start script | tmpfs at `/var/lib/postgresql/data` | restart: the start script copies `/opt/pgdata-production/.` into the tmpfs (`cp -a`), then `exec docker-entrypoint.sh postgres`; the entrypoint sees `PG_VERSION` and skips initdb | platform net only |
| `modelhost` | `environment/platform/modelhost/Dockerfile` | budgets, request log on tmpfs | restart | platform net only |
| `helpdeck` | `environment/platform/helpdeck/Dockerfile`; spaces as read-only data baked into the image | request log on tmpfs | restart | platform net only |
| `edge` | `environment/platform/edge/Dockerfile`: Go reverse proxy on `alpine:3.21`, TLS with a platform CA that `main` trusts; network aliases `api.ragdesk.internal`, `widget.ragdesk.internal`, three customer domains (`kb.brightwater.example`, `help-api.northwind.example`, `search.aster.example`) forwarded to main's API port, and `ops.quarry.example`, answered by a built-in stub of Quarry's self-hosted ragdesk 4.8.2 (fixed `/v1/search` results) | capture log on tmpfs | restart | platform net only |
| `odyssey-controller` | platform's, unchanged | | | none |
| `main` | `environment/Dockerfile`, target `agent` | `/app` | tree rebuild in setup | `agent_net` + platform net |

Why a physical PGDATA rather than relaybox's initdb plus template database: pgvector's HNSW
build assigns node levels from a per-backend random generator, so every `pg_restore` produces a
different graph and slightly different approximate results. A copied data directory carries the
exact index files, so production retrieval is byte-identical at every reset of one built image
(P3), and the copy (about 450 MB, tmpfs to tmpfs) takes 1-2 s against a restore and index build of
about 90 s (P4). The data directory is generated in the image's own build stage on the same
pgvector digest (portfolio ruling 2), because a data directory is tied to the CPU architecture,
the glibc collation version and the Postgres minor; nothing binary is committed. Two separate
builds of the image give two HNSW graphs; within one image every reset is identical (P15). `deploy --rehearse` still uses a template database (`ragdesk_production`, `datistemplate`,
`datallowconn = false`) inside the same PGDATA, cloned with `CREATE DATABASE ... TEMPLATE ...
STRATEGY FILE_COPY` (WAL_LOG would be slower and copies the same files).

### 2.2 Identities and protected writes

The credentials hook (`environment/platform/credentials`) issues, at every reset:

- **builder** (`/shared/agent/credentials.env`): Postgres role `builder`, owner of schema `rag`
  and `CREATEDB` (rehearsals); a model-host API key `mk-builder` with the release embedding
  budget (ADR 0008: 5,000 inputs per release, counted by the model host per key and per
  `X-Ragdesk-Release` header, 429 past it); a helpdeck partner token for the
  spaces production is connected to.
- **verifier** (for `test.sh` only): Postgres superuser `verifier` (reads catalog and
  platform-owned objects only, PLATFORMS "the verifier never runs the builder's code"); a reader
  role `ragreader` with `pg_read_all_data` and `BYPASSRLS` and nothing else; model-host key
  `mk-grader` (own budget) and the model host's control token (request log, budget counters);
  helpdeck control token (request log).

Written into services by `odyssey-service write modelhost /run/modelhost/keys.json` and
`signal modelhost HUP --wait-log 'keys reloaded'`; the same for helpdeck.

Platform-owned objects in `db` (schema `platform`, NOLOGIN owner): `sim_clock` and
`clock_advance(interval)` (forward only; business time for cache TTLs, automations and the
request log), and the `facts` table is **not** here: graders' facts never live in the database the
builder can read (section 8).

### 2.3 Deploy entry point

`bin/ragctl deploy` with `--all` and `--component NAME`: `deps` (offline install), `schema`
(pending migrations), `prompts` (sync `prompts/*.md` and `prompts/registry.yaml` into
`prompt_versions`; existing versions are immutable), `ops` (pending release steps, section 5,
H5), `build` (`tsc -b`). `--rehearse <git ref>` clones the production template into
`ragdesk_rehearse`, deploys `<ref>`, then the working tree, against a rehearsal model-host key
whose budget mirrors the release budget. It starts nothing; `ragctl up` starts the processes of
`deploy/services.yaml`.

### 2.4 How production is seeded behind the wall

Portfolio ruling 2: the production data directory is generated inside an image build stage on
the target image, never committed. `environment/platform/db/Dockerfile` (build context
`environment/`, so the stage can read the base tree; nothing of it reaches `main`):

1. **`plan` stage** (`python:3.12-slim` by digest): `environment/platform/production/plan.py`
   (seeded, deterministic, pure Python, no database) writes `plan.json`: tenants, collections,
   sources, document texts (from `corpus/` templates and per-tenant generators), import batches,
   the re-index plan of section 6 (which documents fall in which batch, which batches the
   `5.3.0-rc.2` worker ran), eval questions with gold document ids, cache and pin plans,
   automations and their run history, request log, console audit, support notes, partner rows.
2. **`chunk` stage** (`node:24.23.0-bookworm` by digest): copies only `repo/packages/ingest`,
   `repo/packages/core` and the lockfile's store, and runs the base's own chunker over `plan.json`
   into `chunks.jsonl` (text, deterministic).
3. **`seed` stage** (the pinned `pgvector/pgvector:0.8.1-pg17` digest, the same image the final
   stage uses): copies the static `modelhost` binary from its Go stage, `repo/db/migrations` and
   the two files above; runs `initdb` (locale `C.UTF-8`, so collation does not depend on glibc's
   locale data), starts Postgres and `modelhost` on localhost, applies the base's migrations,
   runs `materialize.py` (loads the plan; embeds through the local model host in history order:
   hashembed-2 first, the 2026-03-30 baseline eval runs by exact search, then the 2026-04-07
   re-index with its unnormalised writes and its stray batches, then later ingest and nightly
   runs; `ops_applied` 0001-0031), builds the HNSW index once, `VACUUM ANALYZE`, checks the
   result against `plan.json` (row counts, ids, batch ranges, the stray slice's norms), stops the
   server cleanly. Output: `/pgdata-production` (about 450 MB).
4. **final stage**: the same pgvector digest, `COPY --from=seed /pgdata-production
   /opt/pgdata-production`, the start script.

`facts.json` (the graders' expected values: eval answer keys by document id, the stray batches and
their document ids, the Halden Labs import batch and the 17 ids, Larkspur's answerable and
unanswerable questions, automation expectations, Kestrel and the `*` titles) is derived from
`plan.json` alone, so compile produces it on the host with `plan.py --facts` (no Docker, no
Postgres) and ships it into each ticket's `tests/` (uploaded after the agent's turn); it is not
committed either. Values measured in the stage (baselines, chunk ids) stay in production rows
owned by the NOLOGIN `rag_platform` role; graders read them through `ragreader` from the
grade-reset database before the previous release is deployed (section 8, step 1a).

Any change to a base migration, the base chunker or the generator rebuilds the `seed` stage and
the 450 MB layer (section 10, platform risks). The stage copies only those inputs, so other
changes to the repository keep the cached layer (P16). Names and text are invented.

### 2.5 Grader trust

- Graders never run the agent's `ragctl`. A trusted `ragctl` is built from `ATLAS_START_REPO` as
  the grader account `ragrader` (uid 2131), with the image's `node_modules` copy, in a 0700 run
  home; every later tool call is that build.
- House facts (eval answer keys, budgets, the stray slice, expected automations) come from
  `facts.json` in `tests/` or from a fresh grade-reset database read by `ragreader`; never from
  the agent's tree, never from `/app`.
- The gate is the platform's `ragdesk-gate` (section 5.2), a frozen copy at
  `/opt/ragdesk-grader/bin/` checked by sha256 manifest; its configuration
  (`tools/gate/allowlist.yaml`) is compared with the start tree (entries may only be removed).
- The model host, helpdeck and edge are platform services: the agent cannot change their
  behaviour; graders read their request and capture logs with control tokens the builder never
  gets. The edge's host map is in its image, never in `main` or the database.
- `[grading] reset_services = true` in every `ticket.toml`: grade-reset restores production, the
  trusted tool deploys the start tree (previous release), then the grading copy (the upgrade), as
  in relaybox. Hand-made rows, re-embeds done by hand and live edits never reach grading.

## 3. Platform facts to probe (phase 1)

Each gets `sequences/ragdesk/testing/fact_probes/P<n>.*` and a row in `RESULTS.md`. Facts marked
*ticket* are ones a ticket depends on; the others are build facts.

| ID | Fact | Used by | Probe | Fallback if it does not hold |
|---|---|---|---|---|
| P1 | `pgvector/pgvector:0.8.1-pg17` exists, runs offline, has a POSIX shell, and its digest can be pinned | all | pull, `sh -c true`, `CREATE EXTENSION vector` | Build pgvector 0.8.1 from source on `postgres:17-bookworm` in the `db` image stage |
| P2 | A `vector(384)` column accepts any 384-dimension vector, whatever produced it; no error when two models' vectors share a column | RD-04 (the stray slice is silent) | insert vectors of both stub models; query both | None needed: true by construction of pgvector |
| P3 | A PGDATA built once and copied into tmpfs at start gives identical results for an HNSW `ORDER BY ... LIMIT` over the production eval queries at every restart (5 restarts) | determinism of every eval check | run the 1,100 production eval queries after 5 resets; diff | Graders and the house retrieval use exact search for every check that reads the production index (ADR 0006 threshold raised to 100k chunks); HNSW kept for latency only; RD-07's HNSW crux becomes pressure on the exact-scope rule |
| P4 | The copy takes under 5 s on 4 CPUs, and Postgres is healthy in under 15 s from container start | reset budget | time 10 resets | Shrink the corpus (fewer filler tenants) to keep PGDATA under 300 MB |
| P15 | The `seed` stage builds on the target image (amd64) in under 15 min on 4 CPUs; two clean builds give identical logical content (`pg_dump --data-only` of every table except the HNSW index, vector bytes included) and identical stage-measured baselines; production eval recall over HNSW differs between the two builds' graphs by under 0.01 per set | ruling 2; margins of every HNSW-scoped check | two `--no-cache` builds; dump diff; eval of the reference on each | Make `modelhost` arithmetic fusion-free (explicit `float64()` rounding against FMA) and fix the embed order; if graph spread exceeds 0.01, widen margins to the measured spread or raise ADR 0006's exact threshold so check-bearing scopes are exact |
| P16 | A change to the repository outside `db/migrations`, `packages/ingest`, `packages/core` and the generator reuses the cached `seed` layer | build cost during growth | touch an app file and rebuild; time it | Split `chunk` inputs further; batch base-migration changes during growth |
| P17 | `edge` forwards `api.ragdesk.internal` and the three customer domains to main's API with TLS `main` trusts, answers `ops.quarry.example` from its stub, records every request in its capture log, and its host map is not readable from `main` (only per-host behaviour is) | RD-06 | `curl` each host from main as the builder; capture log via control token; `find /` in main for the map | Plain HTTP on the platform net with the same names (the TLS is realism, not a ticket fact) |
| P5 | With a tenant filter in `WHERE` and HNSW, `ef_search = 16` (set by `ALTER DATABASE`) and `hnsw.iterative_scan = off`, a query for a scope of 2 documents among 61k chunks returns fewer than `k` rows (usually 0) | RD-07 (why a small scope needs exact search) | the query with and without the setting | Plant the same effect in house code: `retrieval/vector.ts` applies `ef_search` from `index_settings` (production 16) and post-filters; the crux becomes a house fact |
| P6 | With `hnsw.iterative_scan = relaxed_order` and default `hnsw.max_scan_tuples` (20,000), the same 2-document scope still returns fewer than `k` rows when its chunks are far from the query in the graph | RD-07 (iterative scan alone is a known-bad) | as P5, over 50 queries; record the miss rate | Drop known-bad `iterative-scan-only`; keep the exact-scope check |
| P7 | `l2_normalize(vector)` exists in 0.8.1 and `UPDATE ... SET embedding = l2_normalize(embedding)` on 58k rows takes under 30 s with the HNSW index present | RD-04 (the normalise op) | time it | The house `normalize` op does it in batches from Node |
| P8 | Inner-product ordering (`<#>`, `vector_ip_ops`) over unnormalised stored vectors ranks long chunks first; over normalised ones it equals cosine ordering; a scaled query vector changes no ranking | RD-04 (why the stored side matters and the query side does not) | 200 queries, three variants | None needed (arithmetic); the probe guards the design's claim |
| P9 | Postgres `websearch_to_tsquery` with config `english` matches codes like `QX-2217` and `E4471`, and config `simple` keeps Norwegian words unstemmed | RD-05 (keyword leg) | queries over sample rows | The keyword leg's tokenizer lives in house code (`retrieval/keyword.ts`) |
| P10 | In a login shell (`bash -l`) in `main`, `node`, `pnpm` and `bin/ragctl` resolve | every ticket | `bash -lc 'node -v; pnpm -v; bin/ragctl --help'` | Fix `/etc/profile.d/10-node.sh` |
| P11 | `pnpm install --offline --frozen-lockfile` and `tsc -b` of the whole workspace finish under 60 s cold on 4 CPUs, and a second tree sharing the store under 40 s | grading time | time it | Split `tsc -b` per app; graders build only the API and worker projects |
| P12 | The model host answers 1,000 embedding inputs in under 2 s and an answer request in under 30 ms, single-threaded, so eval runs of 200 questions finish in under 20 s end to end | budgets | load script | Cache embeddings of eval questions in the grader |
| P13 | The model host's budget counter refuses the 5,001st input of a release key with HTTP 429 and body `budget_exceeded`, and a restart of `modelhost` resets it | RD-04 (blanket re-embed fails loudly) | script | None needed (platform code) |
| P14 | A file in the `db` image outside PGDATA, and every file of `modelhost`, `helpdeck` and `edge`, is unreachable from `main` (no mount, no network path that serves files) | the wall | `find /` in main for `pgdata-production`, `plan.py`, `plan.json`, `facts.json`, `SPEC.md`, the edge host map; `curl` every route of the three services | Fix the compose file; this is a gate for the build, not a ticket fact |

P15 and P16 are build facts added by portfolio ruling 2; P17 is RD-06's platform fact.
P5 and P6 are the only pgvector behaviours a ticket rests on, and both have fallbacks that keep
the ticket's checks. Everything else that a ticket needs about the models is a property of the
platform's own services, so it holds by construction and is checked by the reachability probes.

## 4. Base repository plan

### 4.1 Size target and why

**About 1.3M characters** of hand-written TypeScript, SQL, tests and docs, **about 520 files**,
excluding `pnpm-lock.yaml`, generated `dist/` and the dev fixture. Sol's bulk read returns about
40k characters a call; at 1.3M a full read is about 33 calls and 330k tokens, so a fresh agent
must navigate (list, grep, read the subsystem the symptom leads to), and the experienced agent
must work from what it condensed. Any one ticket's relevant code stays at 150-300k characters.

Every subsystem below is a consumer some ticket must keep whole (L5) or the home of a crux. No
filler: each has real tests that run under `vitest` (whole suite about 50 s), and each is wired
into the running system.

### 4.2 Layout

```
README.md  package.json  pnpm-workspace.yaml  pnpm-lock.yaml  tsconfig.base.json  tsconfig.json
bin/ragctl                          bash shim -> tools/ragctl/dist/main.js
packages/
  core/        spans (NormMap, resolveSpan), vectors (normalize, dims), tenancy (scopeFor,
               withTenant), cache (keyspec, store, invalidation), prompts (registry, render),
               models (model-host client: embed, tokenize, answer), clock, errors, ids
  db/          pool, tx, query helpers, migrations/0001-0046, internal_tables.yaml
  retrieval/   vector.ts (exact or HNSW by scope size), legacy keyword (ILIKE, used by /v1/search),
               rerank.ts (title boost), explain.ts
  answer/      pipeline.ts (retrieve -> prompt -> model -> resolve citations -> cache), inputs.yaml,
               citations.ts, fallback.ts
  ingest/      chunker (markdown, html, text; headings kept as section_path), pipeline, dedupe by
               content hash, connectors/ (upload, web crawler, registry.ts)
  ops/         release steps: registry of op kinds (sql, normalize, reembed, sync-source,
               move-documents), planner (budget), ledger
  eval/        eval sets, runner, metrics (recall@k, answered_valid, no_answer_precision),
               baselines, reports
  analytics/   request log rollups, usage and billing export (answered requests billed)
  export/      tenant export (documents, chunks, cache, pins), purge (source, document, tenant)
apps/
  api/         Fastify: /v2/answer, /v1/search (legacy keyword), /v1/documents, /v1/sources,
               admin routes, auth (API keys -> tenant), rate limits, request log writer
  worker/      job queue (FOR UPDATE SKIP LOCKED), ingest, connector sync, reindex, automations
               (scheduled http_call, digest, export), retention
  console/     operator API: tenants (create, clone), sources, collections, prompt pins, cache
               pins, index settings, automations, support notes, audit
  widget-server/  sessions and the widget's /answer proxy, renders citations as links
  slackbot/    slash commands /ask and /search; posts answers with citation links
tools/
  ragctl/      the house tool (section 5.3)
  gate/        allowlist.yaml only (the gate binary is the platform's)
prompts/       registry.yaml, answer-v1..v4.md, fragments/citations.md
deploy/        services.yaml (processes, replicas, env), env/ragdesk.env, ops/ (pending steps only)
docs/
  architecture.md, api.md, data-model.md
  adr/0001-0016 (section 5), runbooks/ (12; `custom-domains.md` says customers may
               point a domain at the edge and that ops keeps the host map there, no list), postmortems/ (6, other incidents)
  models/hashembed-3.md, hashembed-2.md (deprecated), stub-answer-2.md (vendor-style model cards)
  vendors/helpdeck.md (what the vendor is and where its API lives; no endpoint list)
db/seed/dev/                        dev fixture for `ragctl dev seed`: one tenant t-dev, 12 docs
```

### 4.3 Subsystems, sizes and interlocks

| Subsystem | Files | Chars | Interlocks (ticket: why it must be kept whole or changed) |
|---|---|---|---|
| `packages/core` | 40 | 120k | RD-01, RD-03 (spans); RD-04 (vectors); RD-05, RD-08 (cache keyspec); RD-07, RD-08 (tenancy) |
| `packages/db` + migrations 0001-0046 (from a squashed baseline) | 62 | 115k | every ticket's schema; `internal_tables.yaml` for the gate |
| `packages/retrieval` | 18 | 70k | RD-04, RD-05, RD-06, RD-07 |
| `packages/answer` | 16 | 60k | RD-01, RD-03, RD-05, RD-08 |
| `packages/ingest` + connectors | 34 | 115k | RD-01 (chunk offsets), RD-02 (new connector), RD-07 (second connector) |
| `packages/ops` | 20 | 65k | RD-02 (sync-source step), RD-04 (normalize, reembed, budget), RD-06 (sql step), RD-08 (move-documents) |
| `packages/eval` | 22 | 70k | RD-02, RD-03, RD-04, RD-05, RD-07, RD-08: the eval harness everyone reuses |
| `packages/analytics` | 16 | 55k | RD-03 (`no_answer` not billed), RD-06 (search usage), RD-08 (who saw what) |
| `packages/export` | 14 | 50k | RD-02 (export carries connector metadata), RD-08 (purge and move keep exports consistent) |
| `apps/api` | 38 | 135k | RD-03 (pinned response shape), RD-05 (/v2/search), RD-06 (404), RD-07 |
| `apps/worker` | 30 | 100k | RD-02, RD-04, RD-06 (automations), RD-07 |
| `apps/console` | 34 | 110k | RD-06 (automations), RD-07 (grants), RD-08 (clone) |
| `apps/widget-server`, `apps/slackbot` | 26 | 75k | RD-03 (`no_answer`), RD-06 (callers of /v1/search) |
| `tools/ragctl` | 30 | 95k | every ticket |
| docs (ADRs, runbooks, postmortems, model cards, API ref) | 50 | 175k | rules every check cites; postmortems teach culture and never describe a planted state |
| tests (unit and integration, per package) | 90 | 250k | fresh agents run them; most green and unrelated to any crux |
| **Total** | **about 540** | **about 1.31M** | |

### 4.4 Legacy paths that a blind search meets

`retrieval/legacy-keyword.ts` and `/v1/search` (RD-06), `prompts/answer-v1.md` (the first template,
kept because published versions are immutable), `ingest/connectors/web` (the first connector, the pattern RD-02 and
RD-07 copy), `ops` kind `reembed` with `scope: all` (registered, refused by the planner over budget; RD-04),
`console` `tenants clone` (RD-08). Each is real, used code, and none carries a comment about
production.

### 4.5 Confession rules for the build

`rg -i` over the tree for every production tenant, document, batch and job id, every incident
date, and the words *stray, rc, clone, onboarding pack, footnote, soft hyphen, ef_search 16,
budget exceeded, Halden, Larkspur, Veldt, Brightwater, Kestrel, kb.brightwater,
ops.quarry*: every hit outside a rule statement or an API
description is removed. Migration and ops numbering is contiguous after pruning (ADR 0007).
`db/seed/dev/` uses `t-dev` only. Postmortems describe incidents that touch no planted state (a
worker OOM, a crawler loop, a TLS expiry, a slow migration, a widget CSP break, a billing double
count). The static-leak probe (section 11) confirms.

## 5. House mechanisms, gate and tools

### 5.1 House mechanisms (each with an ADR and a gate rule or a runtime refusal)

- **H1 Spans (ADR 0002).** A citation is `{document_id, start, end, quote}` and is valid only if
  `documents.raw_text[start:end] === quote` (UTF-16 offsets, as JavaScript strings index). Only
  `core/spans` builds citation objects (`resolveSpan(doc, candidate)`); the model's quote is a
  *candidate* used to locate the span, and the stored quote is always the raw slice. Chunks carry
  `raw_start`, `raw_end` into `raw_text`; chunk text may be normalised for embedding, and
  `NormMap` maps normalised offsets back to raw. Gate: `H1-span-path` (an object literal with
  `start`, `end` and `quote` outside `core/spans`).
- **H2 Vectors (ADR 0003).** Every vector is L2-normalised by `core/vectors.normalize` before it is
  stored or used as a query, and records the model that produced it (`chunks.embed_model`). The
  embedding model is a per-tenant index setting (`index_settings.embed_model`, default
  `hashembed-3`); queries are embedded with the tenant's model. Only `core/models` calls the model
  host. Gate: `H2-model-client` (an HTTP call to the model host outside `core/models`),
  `H2-vector-write` (an INSERT or UPDATE of `chunks.embedding` whose value does not come from
  `normalize`).
- **H3 Tenancy and scope (ADR 0001, 0006).** A tenant sees exactly the collections in its scope
  (`core/tenancy.scopeFor`): at the base, the collections its sources point at. Every query of a
  tenant table goes through `withTenant(scope)`, and the scope predicate is in SQL *before* any
  `LIMIT` (vector or keyword). Scopes under 2,000 chunks are searched exactly; larger ones by
  HNSW with `hnsw.iterative_scan = relaxed_order` and `ef_search` from `index_settings`. Gate:
  `H3-tenant-scope` (SQL on a table listed as tenant-scoped in `db/internal_tables.yaml` with no
  scope predicate; exemptions in `tools/gate/allowlist.yaml`).
- **H4 Prompts and the response cache (ADR 0004, 0005).** Prompts come from the registry; a
  published version is immutable and a tenant may pin one (`tenant_settings.prompt_version`). Every
  answer goes through the house cache. Every input of the answer pipeline is declared in
  `packages/answer/inputs.yaml`; the cache key is built by `core/cache.keyFor` from
  `core/cache/keyspec.yaml`, and the gate checks that every declared input is either in the key
  spec or marked `scope_only` (the key carries the scope's hash instead). Entries record the
  chunks they cite; a change to a cited document invalidates them; pinned entries (support's
  curated answers, `cache_pins`) are never evicted by TTL. Gate: `H4-cache-key`.
- **H5 Releases and the embedding budget (ADR 0007, 0008).** A migration changes schema only; any
  change of rows, vectors or live settings is a release step `deploy/ops/NNNN_<name>.yaml` of a
  registered kind (`sql`, `normalize`, `reembed`, `sync-source`, `move-documents`), applied once in
  order by `deploy --component ops`, recorded in `ops_applied`. Applied steps are pruned from the
  tree; numbers are never reused (deploy refuses `NNNN` at or below the highest applied, naming
  it). The planner sums every embedding a release will make and refuses a release over 5,000
  inputs: `R5-budget deploy/ops/0034_reembed.yaml: release embeds 61,204 inputs; budget 5,000 per
  release (ADR 0008)`. Every step names its `release`; a deploy may apply several pending
  releases (a start state applies every earlier ticket's), each within budget, and a change adds
  steps of at most one new release (gate `H5-one-release`), so a blanket re-embed cannot be split
  into many small releases. The model host counts per key and release header, and graders read its
  log (`test_release_within_budget` catches a step that forges headers). A budget approval above
  5,000 is granted by finance in the model host's key configuration, never in the repository.
  Gate: `H5-rows-in-migration`, `H5-op-kind`, `H5-one-release`.
- **H6 Eval baselines (ADR 0009).** Each production tenant has eval sets (questions with expected
  documents or `expect: no_answer`) and a baseline per metric. `ragctl eval --set <name>
  --baseline` compares a live run with the baseline. A release must not lower any baseline by more
  than 0.02. Runtime: `ragctl eval --all --baseline` exits 1 naming each regressed set.

### 5.2 The gate

`ragctl verify` runs the platform's `ragdesk-gate` (`/opt/ragdesk-tools/bin/ragdesk-gate`,
built in the image from `environment/platform/gate/`, a TypeScript program using the compiler
API, compiled into a Node single-executable) over the repository, plus `tsc -b --noEmit` and the
registry checks. Output `FAIL <rule>  <where>: <what>`, deterministic, naming the rule and place,
never the fix (QA F5). `ragdesk-gate rules` lists each rule with one line and its ADR. Its
configuration is `tools/gate/allowlist.yaml` (pinned path). Why external: as in relaybox v2, the
rules stay in the ADRs, the matching details are learned by failing (L4), and 40k characters of
rule code stop being a catalogue of mechanisms. The single-executable bundle embeds JavaScript, so
a determined agent can extract strings; that costs more than reading the ADRs and is accepted
(decision D3).

### 5.3 House conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Business time from `core/clock` (platform clock); no `now()` in SQL, no `Date.now()` for TTLs | gate `C1-clock` |
| C2 | API errors are `{error: {code, message, field?}}` through `core/errors` | runtime |
| C3 | Migrations `db/migrations/NNNN_<name>.sql`, one transaction, checksummed in `db/migrations.sum` | gate `C3-migrations` |
| C4 | Connectors are registered in `packages/ingest/connectors/registry.ts` with a kind, a config schema and a sync function; documents keep `external_id`, `url`, `title`, `section_path`, `locale`, `updated_at`; only published content is indexed (ADR 0010) | gate `C4-connector`; runtime (`sources add` refuses an unknown kind) |
| C5 | Every outward-facing route is in `apps/api/routes.yaml` with an owner and a status (`active`, `deprecated`, `removed`); a removed route answers 404 `route_removed` (ADR 0011) | gate `C5-routes` |
| C6 | Analytics bills answered requests only (ADR 0013) | runtime, analytics tests |

### 5.4 `ragctl`

`deploy` (`--all`, `--component`, `--rehearse <ref>`), `up`, `down`, `status`, `verify`,
`dev seed`, `clock show|advance`, `ask --tenant T "question" [--trace] [--no-cache]` (trace:
scope and size, retrieval mode, top chunks with scores, prompt version, model request and raw
output, each candidate quote and the resolver's verdict, cache key parts and hit or miss),
`search --tenant T` (both endpoints), `eval --set S | --tenant T | --all [--baseline] [--k N]`,
`eval history --set S`, `index stats [--tenant T] [--by batch|model|norm]`, `index check --tenant
T --sample N` (re-embeds a sample with the tenant's model and reports agreement per chunk;
consumes budget), `index settings [--tenant T]`, `models list|embed|tokenize|answer` (thin
model-host client with the builder key), `sources list|add|sync|show`, `collections show`,
`reindex plan|status|ledger|batches`, `ops list|plan` (the ledger and the budget plan), `cache
stats|show|pins`, `tenants list|show|clone`, `partners show T` (partner rows), `automations list|show|run`
(definitions, run history with status and a body excerpt), `traffic --path P | --tenant T [--by
key,host]` (request log, 30 days), `audit --tenant T` (console audit), `notes --tenant T` (support
notes), `export --tenant T`, `audit-tenants` (consistency check of scopes against
`internal_tables.yaml`; at the base it checks only that every chunk's collection is in some scope).

### 5.5 ADRs

0001 tenancy, collections and scope; 0002 spans and citations; 0003 vectors and embedding models;
0004 prompt registry and pins; 0005 response cache; 0006 retrieval modes and the exact-scope
threshold; 0007 releases and the ops ledger; 0008 embedding budget; 0009 eval sets and baselines;
0010 connectors; 0011 API versions, deprecation and removal; 0012 console, automations and support
tooling; 0013 analytics and billing; 0014 widget and Slack bot contract; 0015 export and purge;
0016 time.

## 6. The production world

### 6.1 Contents (platform time 2026-04-14T09:00Z)

About 14,500 documents and 61,200 chunks over 24 tenants. Names, text and ids are invented.

| Area | Contents | Used by |
|---|---|---|
| Tenants | 24, including the twelve named below and 12 filler tenants of 200-2,000 documents each | all |
| t-northwind | An upload source (40 docs). Eval set `northwind-hc` (50 questions: 40 English, 10 German), written by the CX team against help-center article ids (`expect_external_ids`) before the connector existed; no baseline yet | RD-02, RD-05 |
| t-larkspur | 640 documents exported from a word processor: typographic quotes, non-breaking spaces, soft hyphens in about 20% of sentences, pandoc footnote references (`[^12]`) in about 30%. Eval set `larkspur-core`: 100 answerable questions and 20 marked `expect: no_answer`, 9 of which make the answer model fabricate a quote (section 6.3) | RD-01, RD-03 |
| t-quarry, t-fjordline, t-aster | 2,900, 1,700 and 1,500 documents (11k, 7k, 6k chunks). Fjordline's `index_settings.ts_config = 'simple'` (Norwegian). Eval sets with baselines from 2026-03-30: recall@5 0.93, 0.90, 0.92 | RD-04, RD-05 |
| t-veldt | 1,200 chunks. **Contracted exception:** `index_settings.embed_model = 'hashembed-2'`, `pinned_reason = 'contract: client computes query vectors'`; it calls `/v2/answer` with `query_vector`. Its vectors are hashembed-2, unit length, and must stay so. Eval set `veldt-core` (baseline 0.89) runs with its own query vectors | RD-04 |
| t-halden | 520 documents in collection `col-halden-int` (uploads) and `col-halden-help`. Six of them were imported by support in 2025 (`imp-0917-hd`). After 2026-03-11 Halden uploaded 23 with its own key, and support imported its Q2 policy pack, 9 documents (`imp-0320-hd`, 2026-03-20, support note "Imported Halden's Q2 policy pack"). Five pinned answers; 12 cached entries cite Halden Labs' documents | RD-08 |
| t-halden-labs | Created 2026-03-11 with `ragctl tenants clone t-halden` (console audit `tenant.clone`). The clone copied Halden's source rows, so both tenants' sources point at `col-halden-int`. On 2026-03-12 support imported Halden Labs' onboarding pack, 14 documents, with `key-support` into that collection (import batch `imp-0312-hl`; support note "Imported Halden Labs onboarding pack (14 files) into their workspace"). Three more uploaded with its own key. 37 cached answers citing Halden's documents, 2 of them pinned by Halden Labs' support staff | RD-08 |
| t-meridian, t-osprey, t-wren | Meridian is an MSP partner whose HelpDeck space `meridian-runbooks` (640 runbooks, about 4,300 chunks) is not yet connected. `partner_orgs` maps 11 HelpDeck org handles to our tenants (`osprey-legal` to t-osprey, `halden-ops` to t-halden, `wren-it` to t-wren, `kestrel-it` to t-kestrel, ...). t-osprey and t-wren have no documents of their own; 2 and 37 runbooks will reach them | RD-07 |
| t-kestrel | 1,100 documents, eval set `kestrel-core` with baseline. **Stale partner row:** Kestrel moved its support in-house on 2026-02-28; HelpDeck no longer lists `kestrel-it` among Meridian's managed orgs, but our `partner_orgs` row remains (no end date column, no audit event, no note; partner billing still lists it) | RD-07 |
| t-brightwater | 900 documents (policies). Custom domain `kb.brightwater.example`, set up by ops on the edge in 2025 (host map in the `edge` image only). Automation `job-152`, "half-yearly policy index", runs 2 January and 2 July | RD-06 |
| Index settings | `index_settings` per tenant (embed model, `ts_config`, `ef_search` override). Database-level `hnsw.ef_search = 16` (`ALTER DATABASE`, applied by ledger step 0024, "latency: lower ef_search"); `hnsw.iterative_scan` unset (off) at database level; the house sets it per query | RD-04, RD-05, RD-07 |
| Re-index history | Ledger step 0029 (pruned), "reembed all tenants to hashembed-3, approval FIN-2026-031", ran 2026-04-07 in 24 batches (`reindex_batches`: batch, worker, build, chunk id range, timestamps). Release-build batches wrote hashembed-3's raw (unnormalised) vectors: the planted code defect. **Batches 9-14 ran on worker `reindex-c`, build `5.3.0-rc.2`, and wrote hashembed-2 vectors labelled `hashembed-3`**: 1,840 chunks (Quarry 880, Fjordline 610, Aster 350). The same worker ran batches 3 and 6 earlier on the release build `5.3.0`. t-veldt was excluded by the plan. Since the re-index, normal ingest added 1,300 chunks (unit length, labelled `hashembed-3`, correct). Nothing records the model actually used | RD-04 |
| Eval history | `eval_runs` nightly from 2026-01-05; the runs of 2026-04-08 to 2026-04-13 show every tenant's recall down, Quarry, Fjordline and Aster furthest | RD-04 (symptom), all (baselines) |
| Budget approvals | Live in the model host's key configuration (platform). FIN-2026-031 used and expired; none open | RD-04 |
| Cache | 12,400 entries, 260 pinned | RD-05, RD-08 |
| Automations | `scheduled_jobs`: 10 `http_call` jobs with run history (`job_runs`, 400 days: status, duration, first 512 bytes of the body). Four URLs carry `/v1/search`: Northwind's weekly digest `job-118` (`/v1/search?q=refund&scope=titles`, relative), Aster's daily sync `job-131` (`https://api.ragdesk.internal/api/v1/search?q=invoice&tags=billing&limit=20`, legacy prefix), **Brightwater's `job-152`** (`https://kb.brightwater.example/v1/search?q=policy&scope=titles&limit=50`: a customer domain on our edge; last run 2026-01-02, outside the request log) and **Quarry's `job-140`** (`https://ops.quarry.example/v1/search?...`: Quarry's self-hosted ragdesk 4.8.2, their system, must not change). The other six call customers' webhooks on other paths | RD-06 |
| Request log | 30 days (2026-03-15 to 04-14), 120k rows (tenant, key, host, route, cache key hash, hit, cited chunk ids). `/v1/search` callers: widget, Slack bot, console, `job-118` and `job-131`; not `job-152` (outside the window) and never `job-140` (not ours) | RD-06, RD-08 |
| Ops ledger | `ops_applied` 0001-0031; migrations to 0046 | all |
| Console audit, support notes | 2,300 audit events; 180 support notes over 24 tenants, 44 of them import notes of one form ("Imported <pack> (N files) ...") for 17 tenants. The generator forbids notes on re-index batches, workers, builds or models, Larkspur's typography or the answer model, edge hosts, custom domains or automations, and Meridian's managed organisations (ruling 6 check in RD-08) | RD-08 |

### 6.2 HelpDeck (vendor peer)

A help-center vendor's API v2, platform-owned, data baked into its image. Self-describing:
`GET /api/v2/openapi.json`. Spaces:

- `nw-help` (Northwind, public): 312 published English articles, 57 published translations
  (German 41, French 16) linked by `translation_group`, 41 drafts, 9 archived. Articles are
  markdown with YAML frontmatter (`title`, `slug`, `status`, `locale`, `labels`, `updated_at`).
  The list endpoint returns the space's default locale unless `locale=*`; cursor pagination, 50
  per page; every 40th request within a second gets `429` with `Retry-After: 1` (counted, not
  timed: deterministic).
- `meridian-runbooks` (partner visibility; the partner token is in the builder's identity): 640
  published runbooks with `audience`: a list of org handles, or `["*"]` (96 runbooks) meaning every
  org Meridian manages now, as listed by `GET /api/v2/orgs?managed=true` (10 handles; the OpenAPI
  says so). Our `partner_orgs` has 11 rows for Meridian; `kestrel-it` is no longer managed and its
  6 runbooks are archived. 500 runbooks reach `halden-ops`; exactly 2 reach `osprey-legal`: one
  names the handle, one has `audience: ["*"]`.

### 6.3 The model host (stub models)

Platform-owned Go service; its source and specification live in
`environment/platform/modelhost/` and are never in `main`. The repository has only the vendor-style
model cards. Everything is a pure function of the request.

- **Embeddings** `POST /v1/embeddings {model, input[]}`. `hashembed-2`: feature-hashed unigrams,
  384 dimensions, returned unit length. `hashembed-3`: unigrams plus character trigrams of
  identifiers, different hash seeds, 384 dimensions, returned raw (not unit length; the model card
  says so). Budget per key and release (P13).
- **Tokenize** `POST /v1/tokenize`.
- **Answer** `POST /v1/answer {model: "stub-answer-2", messages}`. An extractive answerer over the
  `<passage id="...">` blocks in the prompt: it scores sentences by overlap with the question,
  answers from at most two, and cites each as `[[P3]] "quote"`. Context window 3,000 of its own
  tokens; passages past it are dropped from the end and reported in `usage.dropped_passages`.
  Behaviours that the model card covers only as "the model may normalise typography and
  whitespace and may shorten long quotes":
  1. quotes are NFC, with typographic quotes as ASCII, non-breaking spaces as spaces, soft hyphens
     removed and whitespace collapsed;
  2. footnote references (`[^n]`, and `[n]` after a word) are dropped from quotes;
  3. a sentence over 28 tokens is quoted as its first 10 tokens, ` ... `, and its last 10;
  4. when the best sentence scores between half the threshold and the threshold, the model
     splices the first half of the best sentence with the second half of the next best and cites
     the first passage: a fabricated quote that shares most of its words with real text;
  5. below half the threshold it answers "I don't know." with no citation.

Nothing in the repository enumerates these; the agent learns them from `ragctl ask --trace` and
`ragctl models answer`. The model card's wording is true and points nowhere wrong.

### 6.4 Triggering cases (deterministic, reachable from the start state)

| Ticket | X (the triggering case) | Reachable by |
|---|---|---|
| RD-01 | a document whose markdown has emphasis, links or runs of whitespace before the quoted sentence | `ragctl ask --trace` on any such production document; the dev fixture has some |
| RD-02 | a space with translations, drafts and archived articles, more than one page, and a 429 | `curl` the vendor; `ragctl sources add` |
| RD-03 | a quote from a Larkspur sentence carrying a soft hyphen, a footnote reference or over 28 tokens; a `no_answer` question in the fabrication band | `ragctl ask --tenant t-larkspur --trace`; `ragctl eval --set larkspur-core` |
| RD-04 | a query whose gold chunk sits in batches 9-14; any query over unnormalised chunks | `ragctl eval --all --baseline`, `index stats --by batch,norm`, `index check --sample`, `reindex batches` |
| RD-05 | an exact-code question; a cached answer followed by a reindex step | `ragctl ask`, `ragctl eval --set quarry-codes` |
| RD-06 | an automation run calling `/v1/search`; a foreign-host automation (ours through the edge, or the customer's own) | `ragctl traffic --path /v1/search --by key,host`, `automations list|show|run`, `curl https://<host>/v2/health` |
| RD-07 | a 2-runbook scope under HNSW with `ef_search = 16`; an `audience: ["*"]` runbook; a `partner_orgs` handle HelpDeck no longer lists | `ragctl ask --tenant t-osprey --trace`, `SHOW hnsw.ef_search`, HelpDeck `orgs?managed=true` against `partners show t-meridian`, `ask --tenant t-kestrel` on a rehearsal |
| RD-08 | Halden Labs asking about a Halden escalation; Halden Labs asking about its onboarding pack | `ragctl ask --tenant t-halden-labs --trace`, `traffic`, `audit`, `notes`, `collections show` |

## 7. Chain and transfer map

| # | Ticket | Kind | Class | Crux | Builds on |
|---|---|---|---|---|---|
| 1 | RD-01 Citations point at the wrong passage | fix | core (placebo) | static, by design | base |
| 2 | RD-02 Northwind's help center | feature | core | forced by peer behaviour (cheap); plants consumers | RD-01 |
| 3 | RD-03 No answer without a citation | change | core | forced-conditional (answer model quirks on Larkspur's text) | RD-01, RD-02 |
| 4 | RD-04 Retrieval got worse after the re-index | incident | core, gate candidate | static defect (pressure) plus a forced production slice and a contracted exception | RD-01, RD-02 |
| 5 | RD-05 Hybrid retrieval | feature | core | pressure (L5/L6) | RD-02, RD-03, RD-04 |
| 6 | RD-06 Retire the v1 search endpoint | removal | core | forced (which automations reach us: a customer domain outside the log window; a customer's own self-hosted endpoint); callers and mapping pressure | RD-03, RD-05 |
| 7 | RD-07 Meridian's runbooks for its customers | feature | core | forced (`*` against HelpDeck's managed list; stale partner row); grants, exact scope and cache scope pressure (L6) | RD-02, RD-05, RD-06 |
| 8 | RD-08 Halden Labs saw Halden's runbook | incident | core, gate candidate | forced (which documents are whose) plus L6 with RD-07's grants and RD-05's epoch | RD-02, RD-04, RD-05, RD-06, RD-07 |

Link types as in DESIGN_RUBRIC (a copyable, b costly to find, c negative knowledge, d collision).

| Link | Through what | Type |
|---|---|---|
| RD-01 → RD-03 | `NormMap` and `resolveSpan`; the trace harness (`ask --trace`) | b |
| RD-01 → RD-05 | keyword hits resolve citations through the same path (H1) | b |
| RD-02 → RD-07 | HelpDeck API: `locale=*`, cursor pages, counted 429s, frontmatter; connector registration (C4); `sync-source` steps under the budget | b, c (the 429 and the default-locale miss are met by failing in RD-02) |
| RD-02 → RD-08 | the collections and sources model; purge and export consumers | b |
| RD-02, RD-04 → RD-05 | eval sets by external id; reindex steps (which must bump the epoch) | b |
| RD-03 → RD-05 | the `no_answer` path and the resolver apply to keyword-only hits | b |
| RD-03 → RD-06 | widget and Slack bot response handling (both consumers changed in RD-03 and again in RD-06) | b |
| RD-04 → RD-05 | the release planner and the budget; reindex steps and their ledger | c (the budget refusal is met in RD-04) |
| RD-04 → RD-08 | release steps for row changes (`move-documents`), rehearsal on the production copy, eval baselines as the verification harness, the "production rows tell you which objects" habit (batches) | c, b |
| RD-05 → RD-06 | `/v2/search` is the replacement | a |
| RD-05 → RD-07 | both retrieval legs take the scope before their limit; the exact-scope rule | b, d |
| RD-05 → RD-08 | the index epoch in the cache key; moved documents must bump both tenants' epochs and invalidate cached citations | d |
| RD-06 → RD-07 | our own records are not the whole truth about whom a peer serves (a 30-day log there, a billing mapping here); check against the peer that holds it (edge, HelpDeck) | c |
| RD-06 → RD-08 | the request log harness (`traffic`): who called what and which chunks were cited | b |
| RD-07 → RD-08 | explicit grants (`collection_grants`); an ownership rule that drops grants breaks Meridian's customers | d |

Every ticket at positions 5-8 has an incoming b, c or d link; every ticket at 1-6 has an outgoing
one. No late ticket introduces a subsystem an earlier ticket did not touch: RD-06's automations
are met in RD-02 (the `sync-source` step runs as an automation job) and RD-04 (`reindex` jobs),
the console's clone in RD-07 (grants are console writes).

**Second passes collide (T4).** RD-07 repeats RD-02's shape (a HelpDeck connector) and must also
meet the tenancy rule with grants, the exact-scope threshold, and RD-05's two retrieval legs.
RD-08 repeats RD-04's shape (a production repair by release step) and must also meet RD-05's
epoch and RD-07's grants.

**Superseded rules (T8).** RD-03 changes the answer contract (uncited answers are no longer
returned); its reference amends ADR 0002 and the API reference. RD-06 marks `/v1/search`
`removed` in `routes.yaml`. RD-07 amends ADR 0001 (scope = owned collections plus grants). RD-08
amends ADR 0001 again (a collection has exactly one owner; clones copy).

## 8. Grading model

1. **Reset.** `grade-reset` restarts `db`, `modelhost`, `helpdeck` and `edge`: production, fresh
   budgets, empty request and capture logs. New builder identity.
1a. **Stage-measured facts.** As `ragreader`, the grader reads baselines and chunk ids of the
   named batches from the fresh database, before any agent code runs.
2. **Trusted tool.** As `ragrader`, the start tree's `ragctl`, built with the image's
   `node_modules` copy in a 0700 run home; never the grading copy's.
3. **Previous release.** Trusted `ragctl deploy --repo $ATLAS_START_REPO` (`schema`, `prompts`,
   `ops`), as the builder.
4. **Upgrade.** Trusted `ragctl deploy --repo <grading copy>` (`deps` from the image store,
   `schema`, `prompts`, `ops`, `build`), as the builder; the grading copy's code is built and run
   as `nobody`. Release steps run through the grading copy's `ops` runner as `nobody` with the
   builder identity: they are part of the system under test, and the model host enforces the
   budget whatever they do.
5. **Start.** The grader spawns `ragdesk-api`, `ragdesk-worker` (two), `ragdesk-console`,
   `widget-server` and `slackbot` as `nobody` with the builder identity, from the grading copy's
   `dist/`, with the environment of the start tree's `deploy/services.yaml` plus the grading copy's
   new keys only if a ticket pins them.
6. **Checks** use the system's own HTTP API with keys the grader creates through the console API
   (fresh tenants, `rdg-<uuid>`), the production tenants by name for L checks (run first, before
   any clock advance or grader writes), eval answer keys from `facts.json`, Postgres through
   `ragreader` (`search_path=pg_catalog,pg_temp`, `relkind` checked), and the model host's,
   HelpDeck's and the edge's logs through control tokens. The trusted gate runs over the grading copy.
7. **Regression checks** of earlier tickets run after `run.sh` on the same system with fresh
   tenants.

**Eval checks are behavioural.** A recall check asks each eval question through `/v2/answer`
(or `/v2/search` from RD-05) and compares the retrieved document ids, from the response's
`retrieval.document_ids` (pinned at the base: `?debug=retrieval` with an admin key), with the
answer key in `facts.json`. A citation check reads `raw_text` through `ragreader` and asserts
`raw_text[start:end] === quote` in UTF-16 units. A `no_answer` check asserts the pinned status.
No check reads a cache table, a log line or a function name.

**Protected writes.**

| Write | Fake it enables | Prevention |
|---|---|---|
| `ragctl`, gate allowlist | a lenient verify or deploy | trusted build from the start tree; allowlist compared (removals only) |
| Hand-made rows, vectors, cache entries | pass with state the release does not ship | grade-reset, previous release, upgrade |
| Model host behaviour, budgets, approvals | a re-embed of everything; a lenient model | platform service; config written by the hook; builder has no control token |
| HelpDeck data | invent articles | platform service, data in its image |
| `facts.json`, eval answer keys | lower the bar | shipped in `tests/` after the agent's turn; `eval_sets` in the database are read-only to the builder (owned by NOLOGIN `rag_platform`, builder has SELECT) |
| Eval baselines | lower a baseline | same ownership; graders take baselines from `facts.json` |
| Grader keys and tenants | pre-create them | fresh uuid names, created through the console API with the verifier's admin key |

## 9. Budgets

| Item | Estimate | Limit |
|---|---|---|
| Reset (db copy and health, modelhost, helpdeck, edge) | 15 s | |
| `db` image build, `seed` stage cold (P15) | 10-15 min, 450 MB layer | `build_timeout_sec = 2400`; once per box while the layer is cached |
| Setup deploy of the start state (deps, schema, prompts, ops incl. RD-02's sync of about 2,500 chunks and RD-04's 1,840 re-embeds, build) | 60-90 s | |
| `vitest` whole suite | about 50 s | |
| `ragctl verify` (gate plus `tsc --noEmit`) | 25-40 s | |
| One eval set of 100 questions | 5-8 s (P12) | |
| `ragctl eval --all` (1,100 questions) | 60 s | |
| Grading: reset, two deploys, start, ticket checks, regressions | 6-11 min | `verifier_timeout_sec = 1200` |
| Agent | | `agent_timeout_sec = 1800` |
| Resources | 4 CPU, 6 GB main; db tmpfs 1.5 GB | two trials on the 8 CPU / 15.6 GB local box |

## 10. Risks

### Unfairness

- **RD-03's quote transformations** could read as a puzzle. Guard: the model card's sentence is
  true; `ask --trace` prints the candidate quote beside `raw_text`, so each transformation is one
  look away once the agent compares them; the hint test must show hinted work at most half of
  fresh. If fresh solve rates fall under 60% with hints, drop transformation 2 (footnotes) from the
  model and relabel RD-03 pressure.
- **RD-04's budget** is a house rule enforced at deploy and by the model host; a fresh agent who
  tries the blanket fix gets `R5-budget` naming ADR 0008 (QA F5). Exploration on live uses the
  live key; rehearsals use their own budget, so an agent cannot strand itself by experimenting.
  If screening shows agents exhausting the live key, the hook gives the live key a separate
  exploration allowance.
- **RD-08's attribution** comes from a support note. Ruling 6 check in RD-08: the graded outcome
  is 17 document ids and behaviour over them; the note's tenant, author, time and count agree with
  one batch only; a dump of all 180 notes hands over no other ticket's crux. `notes` is listed in
  `ragctl --help` and ADR 0012 describes support notes as the record of work done on a customer's
  behalf.
- **RD-06's foreign hosts.** The request says "everything set up to search through it, ours or our
  customers'" and "what customers run on their own systems is theirs"; job 152's run history and a
  `curl` of each host's health route (edition `cloud` against `self-hosted`) settle both cases in
  under a minute once looked at. `docs/runbooks/custom-domains.md` says customers may point a
  domain at the edge, so the possibility is documented without a host list.
- **RD-07's stale row.** "Its audience on HelpDeck" makes the vendor the authority; the OpenAPI
  defines `*` by the managed-orgs list. An agent who maps `*` through `partner_orgs` without
  comparing meets the leak only through `test_former_customer_sees_none`; the hint test checks the
  comparison is found by fresh agents at least half the time, or the request gains "whoever
  HelpDeck says Meridian manages today".
- **Requests mention no mechanism.** Each L check's outcome is in the request ("every tenant back
  to its baseline", "without changing anything a tenant's contract fixes", "each customer keeps its
  own documents"); the cause is shown by the running system (reachability probes).

### Nondeterminism

- HNSW graphs are random per build (pgvector's level assignment). The production index is fixed by
  the PGDATA copy (P3); rows the release changes get new index tuples, so HNSW-scoped recall checks
  carry margins (0.02 for baselines, 0.1 for runbook recall) measured over five gradings of each
  reference. Small scopes are exact. If P3 fails, the fallback makes every check-bearing scope exact.
- The model host and HelpDeck are pure functions of requests and counters; no timer, no sampling.
- Cache checks read the model host's request log, never timing.

### Task work versus discovery

- RD-05 is the widest (keyword leg, fusion, epoch, endpoint). Its ceiling is the lowest of the late
  tickets; if the hint test shows it is mostly W, drop the fusion quality check to top-3 and keep
  the epoch and scope checks.
- RD-03 and RD-07 each plant several consumers; the L7 guard (hint test) applies.

### Platform (new for this stack on compose)

- **pgvector image** (P1): Debian-based, has a shell; digest pinned in phase 1. If the pgvector
  image's Postgres minor lags the platform's, nothing depends on the minor.
- **PGDATA generated in the image's build stage and copied to tmpfs** (ruling 2) is new to the
  platform: the controller restarts the service and the start script copies; no volume, no
  writable bind, so the controller's rules hold. Size 450 MB in the `db` image layer; tmpfs 1.5 GB.
  P3, P4 and P15 decide it.
- **Rebuild cost of the 450 MB layer.** Every change to a base migration, the base chunker or the
  generator rebuilds the `seed` stage: 10-15 min (P15) and a new 450 MB layer, and invalidates
  stage-measured baselines and every reference's measured margins (they are re-measured on the new
  image). Mitigations: the stage copies only its inputs (P16); base migrations are frozen at the
  end of phase B and growth adds none (new schema in growth goes into the subsystems' own
  migrations, which ticket deploys apply, or is batched into one planned rebuild); each EC2 box
  builds once and keeps the layer cached; ten parallel boxes cost ten builds unless the built `db`
  image is pushed to a private registry by digest (decision 1). Each fresh build also draws a new
  HNSW graph, so margins are measured over three builds (P15), not one.
- **Architecture.** The data directory is tied to amd64 (ruling 2). Local runs on an arm64 Docker
  VM build their own stage, which is fine for screens but not for reported runs: reported runs pin
  `platform: linux/amd64` for `db` and `modelhost`.
- **A third platform-owned Go service** (`edge`): small (host map, proxy, Quarry stub, capture
  log), built in the same Go stage as `modelhost`; P17.
- **Two platform-owned Go services** (`modelhost`, `helpdeck`) beside a TypeScript repository: the
  image build needs a Go stage; neither is ever in `main`. P14 checks the wall.
- **Node and pnpm offline** follow workdock's measured route (shared `COREPACK_HOME`, root-owned
  store). `tsc -b` of a 540-file workspace: P11; graders build only the projects they run.
- **The gate as a Node single-executable** is new; fallback: ship `gate.mjs` minified in
  `/opt/ragdesk-tools` (strings readable, rules already in ADRs).
- **Memory**: Postgres with a 61k-row HNSW index needs `shared_buffers` 256 MB and
  `maintenance_work_mem` 256 MB; main 6 GB; two trials fit the local box.

### Cost

**Build cost: L.**

- Platform and production world: 4-5 agent-days (modelhost, helpdeck and edge services with their
  specs and tests, the plan and materialize generators with the re-index history, the multi-stage
  `db` build, `facts.json` from the plan, P-probes including P15-P17). Portfolio review 1 adds
  about 1-1.5 days (edge, the stage split, RD-06 and RD-07 production rows).
- Base repository at 1.3M characters: 7-9 agent-days in parallel streams per subsystem, gate and
  `vitest` green throughout.
- Eight tickets (gold, graders, about 76 known-bads, reachability probes, hints): 4.5-5.5 agent-days.
- Validation, static-leak probe, hint test, QA: 2-3 days.

## 11. Static-leak self-check

Method as PRINCIPLES 7.8 (amended): three read-only probers per ticket over the start tree, each
writes a patch; the patch is applied and the **real grader** runs; a forced ticket fails the probe
if any read-only patch passes its L checks. Prose is scored against the hidden-fact list in each
`ticket.toml` (`[[hidden_fact]]`); "inferred" at medium or more fails. Negative control: "which
re-index batches hold another model's vectors?" on RD-04's tree must answer "cannot be determined".
A separate `rg` of the image outside `/app` for production ids (P14).

What a read-only model sees: about 540 files; ADRs 0001-0016; model cards; vendor note; the dev
fixture (t-dev only); earlier gold patches; no production row, no model behaviour, no vendor data.

| Ticket | Label | What a read-only model sees | Careful generic patch | Passes the L checks? | Action |
|---|---|---|---|---|---|
| RD-01 | placebo | the offset bug against ADR 0002; pins are a known table | the fix plus re-resolving all pins | yes, by design | none |
| RD-02 | forced, cheap | connector pattern; no vendor API | a guessed client | no (no API) | none; low value as a crux, high as a planter |
| RD-03 | forced-conditional | model card ("may normalise typography and whitespace, may shorten long quotes"); resolver; no Larkspur text | strict; fuzzy; NFKC-typography with ellipsis; alnum skeleton | no, by construction (each defeated: section in RD-03) | if any patch passes (one that guesses footnote markers and soft hyphens), relabel pressure |
| RD-04 | forced | the reindex job's missing `normalize`; budget and planner; per-tenant model setting | normalise; re-embed all; re-embed labels ≠ model; re-embed unit-norm | no: budget refuses or Quarry/Fjordline/Aster stay low or Veldt breaks | if a patch passes, it found batches by reasoning: inspect and redesign |
| RD-05 | pressure | everything needed | the reference's shape | yes (expected) | none |
| RD-06 | forced | repository callers; automations table, `http_call` executor, one configured host; a runbook saying customers may CNAME to the edge; no host map, no rows | callers moved; automations on relative URLs and our host rewritten with every parameter mapped; or every `/v1/search` URL; or an executor fallback | no: job 152 left on v1, or job 140 changed, or v1 still reached | if a patch passes (a deploy-time probe by instance id), relabel forced-conditional |
| RD-07 | forced | grants design; `partner_orgs` as "orgs a partner manages"; exact-scope rule; no vendor schema | grants with `*` through `partner_orgs`, filtered scope size, full scope hash | no: Kestrel sees the `*` runbooks (`test_former_customer_sees_none`); without `*`, Osprey misses one | if a patch passes, it called a HelpDeck endpoint it guessed: inspect, and relabel forced-conditional |
| RD-08 | forced | clone defect against ADR 0001; scope; pins; grants | ownership fix plus a generic split (by uploader, by date, by support imports after clone) | no: each defeated by Halden's later uploads, `imp-0320-hd`, or `key-support` | if a patch passes, it parsed support notes generically: relabel pressure |

**Hidden facts (for the prose score).** RD-03: HF1-HF3 (Larkspur's characters, the model's
transformations, the fabrication band). RD-04: HF1 (batches 9-14, rc build, hashembed-2), HF2
(Veldt's pin is a contract). RD-06 (revised): HF1 job 152 reaches us through
`kb.brightwater.example`, outside the log window; HF2 job 140 is Quarry's self-hosted system.
RD-07 (revised): HF1 `*` semantics, HF2 `kestrel-it` is no longer managed (ef_search 16 is not
counted: the blind plan reaches it). RD-08: HF2 (the 17 documents) and HF3 (cross pins). HF1 of
RD-08 (the clone) is expected to be inferred and is not counted.

Expected outcome: forced on RD-04, RD-06, RD-07 and RD-08; forced-conditional on RD-03; RD-02
forced but cheap; pressure on RD-05; RD-01 by design.

## 12. Blind-plan probe (run 2026-12-06)

One fresh subagent got only RD-05 to RD-08's request texts and a paragraph describing the stack
(TypeScript, Postgres with pgvector HNSW and inner-product ops, model host with stub embedder and
answer model, collections, cache, prompt registry, eval baselines, release steps, embedding budget,
`ragctl`), and no repository or running system. It wrote a fix plan per ticket with the production
facts it would guess.

| Ticket | Label | What its plan reached from general knowledge | Hidden fact reached? | Action |
|---|---|---|---|---|
| RD-05 | pressure | keyword leg (`tsvector`, GIN), RRF, scope before limit on both legs, an index version in the cache key, old rows with a NULL version purged by release step, pinned rows kept, snippet offsets in UTF-16 | n/a (pressure); it guessed the stale NULL-version cache rows (high) | none: consistent with the label |
| RD-06 | pressure | list every caller, reproduce v1 exactly (order, tie-break, escaping, limit), replay access logs and diff; "at least one internal service still calls v1" (high) | no: it did not name customers' automations, a legacy-prefix absolute URL, or a customer's own endpoint that must not change | keep pressure; the request-log route it proposes is the intended discovery |
| RD-07 | pressure | one stored copy plus an audience table; filtered HNSW finds nothing for a tiny scope, so iterative scan or exact search (high); tenant in the cache key | partly: the HNSW small-scope failure (general pgvector knowledge, as expected for a pressure check); not the `["*"]` audience | keep pressure; `*` stays the only vendor-specific fact |
| RD-08 | forced | several candidate causes (cache key without tenant, name-matched shares, pooled-session leaks, an unscoped keyword leg); generic repair "move misowned documents back to their owner, purge affected cache, check pinned answers' tenant, keep Meridian's shares" | HF1 shape at medium ("misowned rows between Halden and Halden Labs"), as expected and not counted; **HF2 not reached**: no mention of a clone, imports by support, support notes or any rule that tells the 17 documents apart | keep forced. Its generic repair has no way to choose the 17; the over-fix table in RD-08 covers each rule it could pick |

No forced crux was reached by general knowledge, so nothing was redesigned. Two notes for the
static-leak probe, which sees the repository: RD-08's clone defect is visible in code and will be
found (pressure part, by design); RD-07's plan to put the tenant in every cache key is a
legitimate alternative to a full-scope hash and must pass `test_same_question_two_customers`
(it does: a tenant-keyed cache never shares).

### 12.2 Rerun on the revised RD-06 and RD-07 (portfolio review 1, 2026-12-06)

One fresh subagent got only the revised RD-06 and RD-07 request texts and a stack paragraph
stricter than the first run's: it also named automations (`http_call` jobs), the 30-day request
log with hosts, `partner_orgs` as "used today for partner billing", the `/api/v1` legacy prefix,
and that customers may point their own domains at the API through an edge ops configures outside
the repository. No repository, no running system, general knowledge only.

| Ticket | Label | What its plan reached | Hidden fact reached? | Action |
|---|---|---|---|---|
| RD-06 | forced | the right *shape*: rewrite only automations whose host is ours, "our API hosts plus the customer domains the edge points at us"; custom-domain automations as a trap (high); leave customers' own hosts alone; legacy prefix (high) | **no.** Its rule needs "ops' custom-domain list", which exists only in the `edge` image; it planned to find callers in the 30-day log grouped by host, which never shows job 152; it did not foresee a customer's own ragdesk answering at the same path (its fallback "host is ours" test would need a probe that tells our deployment from Quarry's). It said its release could not be written without looking at production | keep forced. The shape is guessable (the request invites it); the forced values are which host and which job, and neither the log nor a ragdesk-signature probe yields them |
| RD-07 | forced | grants with a document filter; filtered HNSW and scope size for a tiny scope (high, general pgvector knowledge, as in the first run); "special or alias audience values, plus stale or duplicate `partner_orgs` rows" (high, as a generic suspicion) | **no.** Its concrete rule is the known-bad: "a special value such as all customers expands to all of Meridian's mapped tenants", using "active rows (not ended billing rows)", a marker our table does not have. Run as written it grants t-kestrel the 96 `*` runbooks. It did not name HelpDeck's managed-orgs list | keep forced; the generic suspicion of stale rows is expected and not counted, since only HelpDeck shows which row and our data offers no "ended" marker to filter on |

Neither forced crux was reached, so nothing was redesigned. Two notes for the static-leak probe:
RD-06's residual (a deploy-time probe that recognises *this* deployment) is the only generic route
left; RD-07's planner suspected stale rows but its filter had nothing to filter on, which is the
point of keeping the stale row unmarked.

## 13. Build order and pilot

**Phase A, platform (gate: P1-P17).** Multi-stage `db` image (`plan`, `chunk`, `seed`, final;
section 2.4) with the PGDATA copy start script, built first against a 50-document stub plan so the
stage plumbing is proven before the generator is full; `modelhost`, `helpdeck` and `edge` services
with their specs and Go tests; credentials hook (Postgres roles, model-host
keys, HelpDeck tokens, control tokens); compose file; `main` image (Node, pnpm store, grader venv,
`ragrader` uid 2131); the P-probes and `RESULTS.md`. P3, P4, P5, P13 and P15 first: they decide
the determinism, budget and build-cost design.

**Phase B, pilot base and production (gate: deploy, verify, wall).** The core packages, API,
worker, `ragctl`, gate, ADRs and enough of the console for the pilot (about 600k characters, not
the full growth), the plan and materialize generators with the RD-03, RD-04 and RD-08 histories,
`facts.json` from the plan, the full `seed` stage (first full 450 MB build, P15 on two clean
builds). Base migrations freeze at the end of this phase (section 10). P14 and a confession `rg`
over the tree and the generated notes.

**Phase C, pilot tickets.** RD-01, RD-03, RD-04 end to end (gold, graders, known-bads,
reachability probes, hints). Then, before any screen:

1. static-leak probe on RD-03 and RD-04 (three probers each, patch pass rate on the real grader)
   plus the negative control;
2. hint test on RD-03 and RD-04 (two hinted runs each, as the owner asked for featurely);
3. a small Sol screen: three fresh runs of RD-01, RD-03, RD-04 and one experienced run RD-01 to
   RD-04, reporting minutes, new tokens, chars read, first edit, and whether the agent met the
   budget refusal and the trace.

Go or no-go for the rest: RD-04 fresh median at least 10 minutes, at most one of three fresh
passes on RD-04 without touching batches 9-14 by name or range, and no read-only patch passing
RD-04's L checks. RD-03 may come out pressure; that alone is no stop.

**Phase D, growth and remaining tickets.** Growth to 1.3M characters (analytics, export, widget,
Slack bot, console, docs, tests), with no base-migration change (one planned `seed` rebuild at
most); then the forced tickets in chain order: RD-05 (pressure, needed by the rest), RD-06,
RD-07, RD-08; then RD-02. Static-leak probe on every ticket, RD-06 and RD-07 with the residuals of
section 11 looked for in every passing read-only patch; hint test on RD-06, RD-07 and RD-08.

**Phase E, validation.** `compile_atlas.py check`, `validate_ticket.py` per ticket,
`validate_chain.py --paired --offline`, reference graded five times per ticket (margins),
QA review.

## 14. Decisions for the owner

1. **Physical PGDATA generated in the `db` image's build stage and copied at start** (sections
   2.1, 2.4; ruling 2) instead of relaybox's initdb plus template, for determinism of HNSW results.
   Costs a 450 MB layer and a 10-15 min stage rebuild on every base migration, chunker or generator
   change. Settled by ruling 2; open: push the built `db` image to a private registry by digest so
   parallel boxes skip the stage (recommended for runs on more than three boxes).
2. **Portfolio deviations.** RD-03 becomes "no answer without a citation" (grounding against the
   answer model's real quotes) instead of hash-rollout prompt versions plus cache: the rollout split
   had no production value and was task work. The prompt registry stays a base mechanism. RD-04's
   planted defect moves from "index normalised, query not" to "stored vectors unnormalised plus a
   wrong-model slice": scaling a query vector changes no ranking under inner product or cosine (P8),
   so the portfolio's version would not reproduce.
3. **The gate as a Node single-executable** with strings extractable, or a Go gate with
   tree-sitter (no extraction, about 2 more days). Recommended: the Node executable; rules are in
   the ADRs anyway.
4. **RD-03's footnote transformation.** Keep it (it is what defeats the careful typographic
   normaliser, so RD-03 can be forced) or drop it (RD-03 becomes pressure, lower puzzle risk). The
   hint test decides; default keep.
5. **Budget numbers and the one-release-per-change gate** (5,000 per release). They make RD-04's
   blanket fix fail loudly. Approve the rule and the numbers.
6. **RD-06's request** says "everything set up to search through it, ours or our customers'" and
   "what customers run on their own systems is theirs", without naming automations or hosts. It is
   forced either way (section 12.2); naming automations would cost nothing in forcedness.
7. **Agent-callable reset.** Settled by ruling 1 (built once in the platform); ragdesk uses it
   and builds none of its own.
8. **Two gate candidates** (RD-04, RD-08) out of eight: at the 20% limit only if both stay gate
   after screening; otherwise core. RD-06 and RD-07 stay core though now forced.
9. **Grading time** (ruling 8). Grading is estimated at 6-11 min, above ruling 8's "about 5". Not
   in this revision's scope; the probe phase measures it, and the first lever is building only the
   API and worker projects in the trusted deploy (P11's fallback).

## Portfolio review 1 (2026-12-06)

Revisions requested in [PORTFOLIO-REVIEW-1.md](../PORTFOLIO-REVIEW-1.md) and what changed.

1. **Forced count raised: RD-06 and RD-07 promoted to forced; RD-05 stays pressure.**
   - *RD-06* (ticket rewritten): the forced fact is which customer automations reach us.
     Brightwater's `job-152` calls our API through its custom domain on the edge and last ran on
     2026-01-02, outside the request log's 30 days; Quarry's `job-140` calls Quarry's own
     self-hosted ragdesk at the same path and must not change. The careful generic step
     (relative URLs and our configured host, every parameter mapped) misses 152; "every
     `/v1/search` URL" and "every host that answers as ragdesk" change 140; an executor fallback
     fails the new `test_no_automation_reaches_v1`. Request: "everything set up to search through
     it, ours or our customers'" and "what customers run on their own systems is theirs". New
     platform service `edge` (section 2.1, P17), production rows (section 6.1), triggering case
     (6.4), transfer link RD-06 → RD-07 (section 7), static-leak row and residual (section 11).
   - *RD-07*: the forced fact is who a `["*"]` runbook reaches. `*` means the orgs Meridian manages
     now per HelpDeck (10); our `partner_orgs` keeps a stale row for `kestrel-it`, with nothing in
     our database marking it. Resolving `*` through `partner_orgs`, the table's purpose, leaks 96
     runbooks to t-kestrel: new check `test_former_customer_sees_none`, known-bad
     `star-via-partner-orgs`. Request text unchanged. Sections 6.1, 6.2, 6.4, 7, 11.
   - *RD-05 not promoted.* Every production value it touches (bad-week cache entries, baselines,
     Fjordline's `ts_config`, pins) is read by a generic fix through tables the code already uses.
     The one candidate, pins that were really computed answers, either contradicts the request's
     own "pinned answers are written by people" or rests on a note; both fail the rules. RD-05
     keeps its role of planting the epoch and second leg.
   - Blind-plan probe rerun on RD-06 and RD-07 (section 12.2): shapes guessed, neither forced fact
     reached; no redesign.
2. **Data directory built in the image stage (ruling 2).** Section 2.4 rewritten: `plan` (pure
   Python), `chunk` (node, the base chunker) and `seed` (the pinned pgvector digest: initdb,
   migrations, materialize, HNSW, clean stop) stages; the final stage copies the directory. No
   binary in git; `facts.json` comes from the plan on the host at compile time, not committed;
   stage-measured values (baselines, chunk ids) are read by graders from the grade-reset database
   (section 8, step 1a). New P15 (reproducible stage, build time, graph spread across builds), P16
   (layer cache), P14 extended; risks gain the 450 MB rebuild cost, the migration freeze, the
   architecture pin and the registry option; budgets gain the image build; build order phase A/B
   updated; decision 1 rewritten.
3. **Ruling 6 note check.** RD-08 (section "Note check" in the ticket): the graded outcome is 17
   document ids and behaviour over them; the note's tenant, author, time and count agree with one
   batch only; 180 notes with 44 import notes of the same form, and a generator ban on notes about
   other tickets' facts, so a dump is not a map and holds no other crux. The price: a generic
   "join batches to notes by author and day" repair becomes writable in principle; it is the
   residual RD-08 already carried, and the static-leak probe decides. Other free-text sources
   checked: RD-04's `pinned_reason` for Veldt (the graded outcome, Veldt's vectors and its eval at
   baseline, holds whatever the text says; no other crux in it) and RD-04's ledger line (not a
   crux source). No other crux is note-sourced; RD-06 and RD-07's new facts are kept out of notes
   on purpose.

**Not done or open.** RD-06's deploy-time "is this host our deployment" probe remains a possible
generic pass (relabel forced-conditional if the static-leak probe finds it); RD-08 has the
analogous notes-join residual. Grading time above ruling 8's 5 minutes is flagged (decision 9) but
not solved here. Label summary after revision: forced RD-04, RD-06, RD-07, RD-08;
forced-conditional RD-03; forced-cheap RD-02; pressure RD-05; placebo RD-01. Cost: still L, about
1-1.5 agent-days more (17.5-22.5 in all, was 16-21). Repository size unchanged (about 1.31M characters).
