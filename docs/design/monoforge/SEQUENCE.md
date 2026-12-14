# monoforge

<!-- sequence: monoforge | ticket prefix: MO | tool: forge -->

Status: design for the owner's review, 2026-12-06. Nothing is built. It follows the version 2 rules:
[HARDENING.md](../HARDENING.md) §7, including the 2026-12-06 rule that every forced crux must defeat
the generic over-fix. It also follows [PRINCIPLES.md](../../PRINCIPLES.md) §6-7,
[PLATFORMS.md](../PLATFORMS.md), [BUILD.md](../BUILD.md), [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md),
[QA_RUBRIC.md](../QA_RUBRIC.md) and [REVIEW_PROTOCOL.md](../REVIEW_PROTOCOL.md). The
[PORTFOLIO.md](../PORTFOLIO.md) entry was the starting sketch; §14 lists what changed and why.

**Prefix.** `MF` belongs to the built marketfeed sequence, and `MF2-0N` reads like a second
marketfeed. The prefixes in use under `sequences/` and `docs/design/` are AL, CF, DH, FP, FT, GB, GK,
KH, LL, MF, MV, ND, NL, PRC, PS, RB, SL, SY, TF, TP and WD. `MO` is free, so the tickets are
**MO-01 to MO-08**.

| | |
|---|---|
| Sequence id | `monoforge` |
| Ticket prefix | `MO` |
| Tool | `forge` (in the repository). External house tools: `forge-gate`, `infractl` and `ci-runner`, all prebuilt in the image |
| Platform | `compose` |
| Services (reset every step) | `db`: Postgres 17.4 (CI service data, release ledger, registry metadata, platform clock). `infra`: the remote build cache and the artifact registry, a platform-owned Go server. `fleet`: the deployed environments, running released artifacts, and the outside world (mail relay, partners) |
| Service not reset | `platform-data` (no network): fills the read-only volume `/opt/mo-production`, mounted into `db`, `infra` and `fleet` only |
| Architecture | **linux/amd64 for every image and service, on every host** (portfolio review 1). One production world, byte-identical everywhere |
| Language | Go 1.24.4 (a Go workspace), TypeScript 5.7.3 on Node 22.14.0 with pnpm 9.15.4, Protobuf (protoc 29.3, protoc-gen-go 1.36.5, protoc-gen-es 2.2.3), esbuild 0.25.0, vitest 3.0.5 |
| Time budget | 1800 s per ticket |

## 1. The system

### 1.1 What monoforge is

monoforge is the monorepo of **Tarvel**, an invented last-mile delivery company, and the build and
release platform that ships it. The agent works on the developer-platform team. The products are
real, working code, because the platform exists to build, test, release and run them:

| Area | What it is |
|---|---|
| Go services (`svc/`) | `dispatch` (assigns orders to depots by postcode zone; zones are an embedded `zones.json`), `routing` (ETAs, delivery windows; embedded speed tables), `notify` (customer mail and daily digests; built twice, with the `prod` build tag, which signs mail with DKIM, and without it for staging), `billing` (merchant invoices, partner events), `auth` (tokens), `gateway` (public API), `payments` (built only on the PCI pool) |
| Go libraries (`libs/go/`) | `buildinfo` (the `-version` stamp), `testclock`, `calendar`, `money`, `geo`, `mail`, `workpool`, `httpx`, `partners`, `ids` |
| TypeScript (pnpm workspace) | `web/console` (operations staff), `web/portal` (merchants), `packages/sdk` (`@tarvel/sdk`, public), `packages/ui` (`@tarvel/ui`), `packages/schemas` (`@tarvel/schemas`: public generated types and descriptor sets), `docs/` (the docs site) |
| Protobuf (`proto/tarvel/<area>/v1/`) | APIs and events, generated for Go (protoc-gen-go) and TypeScript (protoc-gen-es) |
| `forge/` | **forge**, the house hermetic build runner, written in Go: BUILD graph, rules for Go, TypeScript, Protobuf and genrules, a sandbox, local and remote caching, tests, releases, and the clients for the registry, ledger, CI service and fleet |
| `ci/`, `release/`, `ops/` | Pipelines, quarantine list and owners; the release artifact list; production change files |
| `mobile/` | A small TypeScript app with its own `mobile/Makefile`, built by the mobile team's nightly job |
| Root `Makefile` | Legacy from before forge: the OpenAPI spec, the docs release, the SDK smoke test (MO-06 removes it) |

Production is the running platform: the remote cache's contents, the published artifact versions
and their source roots, the release ledger and what each environment runs, CI history, the CI
pools and their runner images, and the older CI jobs that live only in the CI service. Business time
is a platform clock (`platform.sim_clock`, 2026-12-04T09:00Z, a Friday) that moves only when
advanced, so quarantine expiry, nightly versions and test times are testable.

The chain does eight things:

1. stamps releases without rebuilding everything (placebo);
2. adds a shared auth-token schema with restricted visibility;
3. gets a test that fails only in CI passing again, and refuses unpinned tools;
4. makes the merge queue test only what changed;
5. stops the merge queue throwing out batches for failures they did not cause;
6. retires the root Makefile;
7. adds billing events for partners and an admin server;
8. puts right releases that shipped stale code.

The late tickets turn on what the running platform teaches: what each CI pool really runs with, which
jobs exist only in the CI service, what the registry and the ledger hold, how a production change is
made, and how to tell a published artifact from its source.

### 1.2 Stack and pins

| Component | Pin | Notes |
|---|---|---|
| Go | 1.24.4, `/usr/local/go`, `GOTOOLCHAIN=local`, `GOPROXY=off`, `GOFLAGS=-mod=mod` with a warm module cache | Also pinned as tool `go` in `tools.lock` (tree digest of the GOROOT) |
| Node, pnpm | 22.14.0; pnpm 9.15.4 prepared in a shared `COREPACK_HOME` (PLATFORMS.md, workdock B1) | pnpm store warm and read-only, `--offline` |
| protoc and plugins | protoc 29.3, protoc-gen-go 1.36.5, protoc-gen-es 2.2.3 | The registry also holds protoc-gen-es 1.10.0, and so does one runner image (MO-03, MO-06) |
| esbuild, TypeScript, vitest | 0.25.0, 5.7.3, 3.0.5 | |
| Postgres | `postgres:17.4-alpine` by digest | |
| Python | 3.12 grader venv at `/opt/atlas-grader` (pytest, psycopg[binary], requests) | Graders only |
| Architecture | `linux/amd64`: `platform: linux/amd64` on every compose service, `--platform linux/amd64` on every image stage | Unconditional (portfolio review 1). Build and evaluation hosts are amd64; an arm64 Mac runs the same images under Docker Desktop's Rosetta emulation (P10) |
| Go standard library | Precompiled once at image build (`GODEBUG=installgoroot=all go install -trimpath std` for linux/amd64), shipped as the tool tree `go-std`, pinned by tree sha256 in `tools.lock` like every tool | forge links against it and never compiles the standard library as actions; `gotags` configurations apply to workspace and module packages. forge refuses a `gotags` value that changes the standard library (`netgo`, `osusergo`, `timetzdata`, `purego`) with `H1-gotags-std`. No ticket needs one |

**Login-shell PATH.** Debian's `/etc/profile` resets `PATH`, and the harness shell is a login shell
(relaybox lost about 65 s of every fresh run to this). The `toolchain` stage links `go`, `gofmt`,
`node`, `pnpm`, `corepack` and `protoc` into `/usr/local/bin` and writes
`/etc/profile.d/10-toolchains.sh` (`PATH`, `COREPACK_HOME`, `PNPM_HOME`). `bin/forge` resolves Go
by `command -v`, falling back to `/usr/local/go/bin/go`.

### 1.3 Processes

Nothing of the system runs in `main` as a daemon. `forge` is a command. The product services run in
`fleet`, from released artifacts. The `infra` server (cache on `infra:9092`, registry on
`infra:9093`) and the CI service data in `db` are platform-owned. `forge ci run` hands a pool
emulation to the external `ci-runner`.

## 2. The platform

### 2.1 Services

| Service | Image | Data | Role |
|---|---|---|---|
| `db` | `postgres:17.4-alpine` | tmpfs; initdb restores the production dump | Schema `ci` (pools, images, jobs, runs, results, quarantine history), `release` (packages, versions, stamp manifests, yanks, dist-tags, trains, promotions, environment profiles), `infra` (the ops ledger, `apply_op`), `platform` (clock). All are owned by NOLOGIN platform roles. The builder reads them and changes them only through `infra.apply_op` |
| `infra` | platform image (Alpine, Go server from `environment/platform/infra/`) | tmpfs blob store, restored at start from `/opt/mo-production/blobs.tar.zst` | Remote cache: `GET/PUT /ac/<ns>/<key>`, `/cas/<digest>`, one namespace per pool, a lookup log. Registry: generic artifacts, an npm-protocol endpoint for `@tarvel/*`, tool archives, source roots. Verifier API: the lookup log by request id, and registry truth |
| `fleet` | platform image (Alpine; it runs the released Linux binaries) | tmpfs | Environments `staging`, `prod-eu`, `prod-us` and `prod-edge`, each with a profile (CPUs, relay, partners). It runs, per environment, the artifact versions the ledger has promoted, and restarts a service when a promotion changes. Also a `sandbox` environment the builder may load (`forge fleet try`), the mail relay and sink (records DKIM), partner receivers `acme-erp` and `quillbook` (each decodes billing events with its own `@tarvel/schemas` version), and a verifier truth API |
| `platform-data` | built at image build (linux/amd64), no network | writes `/opt/mo-production` | Holds the production dump, the blob store, fleet's state and the grader-only clean-build digests (§2.7), generated once for linux/amd64; the image build checks their sha256 against the recorded values |

`main` mounts neither `/opt/mo-production` nor `environment/platform/`. Every service uses tmpfs, has
a healthcheck and no writable bind mount (PLATFORMS.md).

### 2.2 Identities

The hook `environment/platform/credentials` (`issue builder|verifier`, `revoke verifier`):

- **Postgres.** `builder` gets `SELECT` on the readable views of `ci`, `release` and `infra`, and
  `EXECUTE` on `infra.apply_op(jsonb)` and `platform.clock_advance(interval)`. It owns no schema:
  this system keeps no state of its own. `verifier` is a superuser that reads only the catalog and
  platform objects; data is read by `reader` (`pg_read_all_data`), per PLATFORMS.md "the verifier
  never runs the builder's code".
- **infra.** Token files written into the service with `odyssey-service write infra
  /run/infra/tokens` and then `signal infra HUP --wait-log 'tokens reloaded'`. The builder token may
  read and write every cache namespace, publish versions (immutable), use the `rehearse/` registry
  namespace, and read everything. Yanks, dist-tags, rebuilds and promotions it can only request
  through `infra.apply_op`, which `infractl` calls. A **pool token** is derived per pool by the
  `ci-runner`; pools whose `network` is `no-egress` get none, so they cannot reach the registry. The
  verifier token reads the lookup log and the truth endpoints.
- **fleet.** The builder token reads status and loads the `sandbox` environment. The verifier token
  creates scratch environments and reads the truth (mail sink, partner logs, the process table).

The agent may wreck production in its own trial. Grade-time reset restores it, so hand-made
state never reaches grading (§11).

### 2.3 The repo/runtime wall: how production is seeded

Everything that happened before the base commit lives outside `environment/repo`:

- CI history;
- the pools, their images and the jobs created in the CI service;
- every published version, its stamp manifest and its source root;
- the ledger, its trains and promotions, and each environment's profile;
- the cache's contents;
- the ops ledger 0001-0063;
- the partners' schema versions.

The repository is the codebase. The running system is production.

**Generator.** `environment/platform/production/build.py` (outside the repo) runs inside the
`platform-data` image build (linux/amd64 only) and is seeded, so its output is byte-identical on
every host. The sha256 of the dump, the blob store and the digest table are recorded in
`environment/platform/production/expected.sha256`, and the image build fails if a rebuild drifts.

1. It reconstructs the source tree of every train from the base tree and a reverse patch series kept
   in `environment/platform/production/history/`, from train 2026.11.1 (2026-11-03) to 2026.12.1
   (2026-12-01), plus the hotfix branch 2026.11.3-hotfix.1.
2. It **replays each release with the base's own forge**, in order, against one `release` cache
   namespace. Every defect the base's key code has acts in the replay exactly as it would have. The
   stale artifacts of MO-08 are therefore produced by the code, not written by hand.
3. It publishes the replayed artifacts, stamp manifests and source roots into the blob store. It
   adds the versions built by the old Makefile path before forge took over (2026.10.1 and
   2026.10.2, stamped `built_by: make`, no source root).
4. It generates CI history (30 days: about 2,000 presubmit runs and 640 merge-queue batches with
   per-target results, about 380k rows). The failures it records are computed by running the real
   failing tests at the recorded test times and pool settings.
5. It writes pools, images, jobs, the ledger, promotions, environment profiles, partner schema
   versions and `infra.ops_applied` 0001-0063 (names and descriptions; `forge ops list` shows
   them).
6. It runs `pg_dump -Fc` of the platform schemas and writes `blobs.tar.zst` (about 380 MB
   uncompressed, mostly binaries), with a sha256 and the hash of the base tree it was built from.
7. **Clean-build digests** (portfolio review 1). For every published version a grader compares
   against a clean build (the five stale versions and the good versions `test_good_versions_untouched`
   names), it builds the version's source root once more with the base forge, **cold** (no remote
   cache, an empty local cache), stamped exactly as `release.rebuild` stamps (the original train
   and commit). A cold build cannot hit a stale entry, so its digest is the correct one whatever
   the key defect. The table goes to `/opt/mo-production/clean-digests.json`, which only `infra`
   mounts, and is served by infra's verifier-only registry truth. About 2 minutes more generator
   time.

**Postgres.** `initdb/30-production.sh` restores the dump into `mo_production` with `pg_restore -j
4`. It marks the database `datistemplate`, then creates `mo` with `CREATE DATABASE mo TEMPLATE
mo_production STRATEGY FILE_COPY` (owner review, workdock: not WAL_LOG). The template stays for
`forge ci history --rehearse` and the graders' scratch copies.

**infra and fleet.** Each start command copies its state from `/opt/mo-production` into tmpfs
before `exec`. fleet then starts each environment's services from the registry, according to the
promotions. The healthcheck waits for `platform:ready`, which is written after the last environment
reports healthy.

**Ledger pruning (ADR 0009).** Production's ops ledger holds 0001-0063. Their files are pruned from
the tree, and the numbers are never reused. `infractl` refuses a step numbered at or below the
highest applied one:

```
infractl: ops/0012_fix_pool.yaml: number 0012 already used by applied step 0012_ci_docs_nightly (forge ops list)
```

The chain's steps start at 0064, and their numbers are not pinned.

**What stays in the repository:**

- `ci/pipelines/*.yaml` (presubmit, merge queue, release), synced to the CI service at deploy;
- `ci/quarantine.yaml` and `OWNERS`;
- `release/artifacts.yaml`;
- `tools.lock`, `WORKSPACE.forge` and the BUILD files;
- `docs/ci/runner-images.md`, which describes how an image lays out its tools
  (`/opt/ci-runner/<image>/tools/<tool>/<version>/`) but not which pool uses which image.

There is a development receiver for the console's API calls, and a dev fixture set (`forge dev
seed`) with different ids and no history.

**Confession rules for the build.** Run `rg -i` over the repository for:

- every production id: pool, image, job, train, version, partner, run, batch and request ids;
- every incident date;
- the words *hotfix, stale, poison, workaround, until fixed, tax_region, vat_scheme, 1.10, Oliwa,
  mq-small, edge, DKIM missing, rollback*.

Every hit outside a rule statement or API description is removed. These words may stay:

- `Oliwa` in `zones.json`'s depot list. The depot still exists for other districts.
- DKIM in `svc/notify/config_prod.go`. It is code.
- The order of `release/artifacts.yaml`, which lists `svc-notify-staging` before `svc-notify`
  ("staging first, so a broken build fails before production's"). It is code, and it matters only
  together with the MO-08 key defect.

Release notes per train live in the registry, not in the repository. Train names and dates are
therefore not readable from the tree.

### 2.4 Go and TypeScript on compose: what is new for this stack

- **Two toolchains and plugins, offline.** The Go module cache and the pnpm store are warm and
  read-only. forge's `tool_source: registry` fetches pinned tool archives from `infra` into
  `~/.cache/forge/tools/<sha>`. The image pre-warms a shared read-only copy in
  `/opt/forge-tools/cache` for `nobody` and the grader accounts.
- **Runner images inside `main`.** A CI runner image is emulated as a directory tree:
  `/opt/ci-runner/runner-2026.06/`, `runner-2026.11/`, `runner-2026.12/` and
  `runner-mobile-2026.09/`, each with `tools/<tool>/<version>/` and a `manifest.json`. These are
  tools, not configuration. Which pool uses which image, and which path, is in `db`. The
  `ci-runner` applies a pool by setting its environment, `GOMAXPROCS` (from `cpus`), its tool
  overrides (as `FORGE_TOOL_OVERRIDES`), its cache namespace, and its registry token (none for
  `no-egress`).
- **Released binaries run in `fleet`.** They are linux/amd64 binaries built by the generator.
  Every host gets the same world with the same digests: amd64 is pinned unconditionally, and an
  arm64 Mac runs it under emulation (P10). There are no per-architecture production builds.
- **Graders build as `nobody` and as `forgegrader`** (uid 2201) from three trusted, read-only
  caches (§2.7). A release of the monorepo with an empty namespace was 2-3 minutes in the first
  draft, mostly compiling the standard library per configuration; with the precompiled `go-std`
  it is about 60-90 s, and a warm one about 15-30 s (P11).
- **Image size.** `main` is about 3.4 GB: Go and its module cache 0.9 GB, Node and the pnpm store
  0.8 GB, the four runner trees 0.3 GB, and the grader venv and psql. `platform-data` is about
  1.1 GB. Its build runs the generator for about 12-18 minutes (§13).

### 2.5 Resets and rehearsals

- Setup's reset and the grader's `grade-reset` restart `db`, `infra` and `fleet`: production
  comes back.
- `forge release --rehearse` publishes to the `rehearse/` registry namespace with a scratch cache
  namespace. `forge fleet try <pkg>@<ver> --env sandbox [--like <env>]` runs an artifact with
  another environment's profile.
- `forge ci run --pool <p> [--job <j>] [-- <targets>]` emulates a pool or job on the working tree.
  `forge ci rerun <run-id>` repeats a recorded run with its pool and test time.

### 2.6 The gate and the ops applier as external tools

- **`forge-gate`.** `forge verify` executes `/opt/forge-tools/bin/forge-gate --repo <root>`. Its
  source is in `environment/platform/gate/`. `forge-gate rules` lists each rule with one line and the
  ADR it enforces. Output is one line per finding, `FAIL <rule>  <where>: <what>`, then a count, and
  exit 1. It names the rule and the place, never the fix (QA F5).
- **`infractl`.** It belongs to the infra team: real teams apply production change files with a tool
  whose source they don't vendor. `forge deploy --component ops` runs `infractl apply ops/`, and
  `forge ops plan` runs `infractl plan ops/`. The **kinds form a closed, declarative set**,
  documented in `docs/infra/ops-kinds.md` and by `infractl kinds`:
  - `ci.pool-set` (fields of one pool);
  - `ci.job-set`, `ci.job-delete` (one job);
  - `registry.yank`, `registry.deprecate`, `registry.dist-tag` (one package version or tag);
  - `release.rebuild` (one version, rebuilt from its source root with the deployed forge and
    published as `<version>-r<N>`);
  - `release.promote` (one artifact version to one environment);
  - `cache.evict` (one namespace and key).

  Every step names explicit objects. Wildcards, ranges and queries are refused
  (`H3-ops-explicit`). There is no code-kind op. This is the structural reason a fix that needs a
  production object cannot be written from the repository: the repair is a list of objects, and
  only production has the list.
- **`ci-runner`.** It is the CI service's runner, used by `forge ci run` and by graders. It runs a
  job's steps with the pool's settings, calling the workspace's deployed forge (`build/forge`).

### 2.7 Grading-time builds (portfolio review 1, ruling 8)

The first draft graded MO-08 in about 1,800 s: five rebuilds at deploy (about 90 s), three or four
scenario releases with empty namespaces (60-200 s each), five clean rebuilds to compare digests,
and full-release regressions. Grading now targets about 300 s for every ticket (P0), with no check
that guards a crux dropped. Three trusted, read-only caches, and a smaller build graph:

| Cache | Built by | Where | Why the grader may trust it |
|---|---|---|---|
| `go-std`, the precompiled standard library | image build | `/opt/forge-tools/cache/go-std` (the agent's copy) and `/opt/forge-grader/go-std` (graders'), pinned by tree sha256 in `tools.lock` | A pinned tool like any other: forge checks its digest (ADR 0004), and the graders' copy is in the manifest. It is outside forge's action keys, so no key change by the agent invalidates it |
| A Go build cache for building the forge binaries themselves (`bin/forge` runs plain `go build`) | image build, from the base tree's `forge/` | `/opt/forge-grader/gocache`, manifested; `cg.seed_cache` copies it into each building account's run home | Go's own cache is content-addressed: an entry is found only for identical inputs. The copy is fresh per run, before any agent code runs |
| A snapshot of production's `release` cache namespace | `grade-reset` restores it from `/opt/mo-production`; the verifier snapshots it as `grade-seed-<uuid>` (server side, metadata only) **right after grade-reset, before any of the agent's code runs** | `infra`, read-only for every token; scenario namespaces are copy-on-write clones of it, writable by the builder | Its entries are production's own, written by the replay. A correct key never hits a stale one for a changed embed or tag; an incomplete key does, which is what the checks look for. The agent's code never writes the seed |

**What the seed buys, honestly.** It saves work only where the agent's key function leaves an
action's key unchanged (most natural fixes add the embed digests and tags only to actions that have
them). A fix that changes every key (always-present `tags=`, allowed) gets no hits from it; then
`go-std` alone keeps a 4-artifact release at about 30-40 s, and §13's budget already assumes that
cold case.

**Smaller build graph.**
- Scenario releases build only what the check observes, with `forge release --only <artifacts>`:
  dispatch and the admin server for the embed check, notify's two variants for the tag check. The
  first draft released all ten artifacts each time.
- The scenarios share namespaces in a fixed order, so each later release is warm except for what
  the check deliberately changes (MO-08's file).
- `test_rebuilds_from_their_own_source` compares each `-r1` digest with the generator's clean
  digest from registry truth (§2.3 step 7) instead of five clean rebuilds at grading. On a
  mismatch, and only then, the grader rebuilds that one version cold with the grading copy's forge
  in an empty namespace and compares with that, so a fix that legitimately changes an action's argv
  (and so the bytes) is judged exactly as before.

## 3. House mechanisms and conventions

### 3.1 Mechanisms (each with a gate)

- **H1 Declared build graph.** Every file under a package belongs to a target in `BUILD.forge`.
  - Targets declare `srcs`, `deps`, `data`, `embedsrcs` (Go), `tools` and `outs` (genrules),
    `visibility`, `gotags` (Go binaries; they apply to the binary's whole dependency closure as a
    configuration) and `tags`.
  - Actions see only declared inputs in the **strict** sandbox (CI). Laptops may use
    `--sandbox=workspace`.
  - forge enforces visibility at analysis time.
  - ADR 0002 and ADR 0005.

  ```
  FAIL H1-orphan-file  svc/routing/windows/holidays_2027.json: file belongs to no target
  FAIL H1-visibility  web/admin/BUILD.forge:14: //web/admin:bundle depends on //proto/tarvel/auth/v1:token_ts, not visible to //web/admin
  forge: H1-visibility: //svc/notify:server may not depend on //proto/tarvel/auth/v1:token_go
  forge: H1-sandbox: GoCompile //svc/routing/planner: open testdata/speeds.csv: not a declared input
  ```
- **H2 Hermetic actions, keys and tools.**
  - **Key.** An action key is the sha256 of: the action kind, its argv, its tool digests, the path
    and digest of every input it reads, the values of the environment variables in
    `WORKSPACE.forge`'s `env_allowlist`, and the configuration (platform, `gotags`).
  - **Cache.** Results go to a local cache and to the pool's remote namespace.
  - **Tools.** Tools are pinned by tree sha256 in `tools.lock`. A pool may name a preinstalled copy
    (`tool_overrides`). forge must use exactly that copy and must check its digest against the pin.
  - **Stamping.** Stamp values reach only the final step of a released artifact.
  - ADR 0003 (keys and cache) and ADR 0004 (tools).

  ```
  FAIL H2-pin  tools.lock#esbuild: tree_sha256 missing
  FAIL H2-env  WORKSPACE.forge:22: env_allowlist names HOME, which differs per user
  ```
- **H3 Production changes through ops.**
  - Pools, jobs, yanks, dist-tags, rebuilds, promotions and cache evictions change only through
    `ops/NNNN_<name>.yaml`.
  - Each step is applied once, in order, by `infractl` at `forge deploy`, and recorded in
    `infra.ops_applied`.
  - A step names explicit objects. Numbers continue the production ledger.
  - ADR 0009 and runbook `production-changes.md` (rules, not steps).

  ```
  FAIL H3-ops-schema  ops/0064_ci_std_tools.yaml: kind ci.pool-set: unknown field "tool_override"
  FAIL H3-ops-explicit  ops/0066_yank.yaml: registry.yank: version "2026.11.*" is a pattern; name each version
  FAIL H3-ops-number  ops/0040_x.yaml: number 0040 is at or below the applied ledger (0063)
  ```
- **H4 Releases, the registry and schemas.**
  - `forge release --train <YYYY.MM.N>` builds every artifact in `release/artifacts.yaml`, in
    order. It stamps each one, then publishes it with its stamp manifest (train, commit, forge
    version, pool, per-action output digests) and its source root.
  - **Versions are immutable.** A version that does not match its source is yanked whether or not
    anything runs it. A corrected build of the same source is published as `<version>-r<N>` by
    `release.rebuild`, and promoted wherever the defective one runs or is the rollback target
    (ADR 0007, runbook `rollback-and-yank.md`).
  - **Public schemas.** `@tarvel/schemas` packages only protos whose visibility is public.
  - **Field numbers and names.** These are never reused across any published schema version
    (ADR 0008, `forge proto-lint`, which checks against `proto.lock` and, with
    `--against <pkg>@<ver>`, a published descriptor set).

  ```
  FAIL H4-public-schema  packages/schemas/BUILD.forge:9: //proto/tarvel/auth/v1:token_proto is not public but is packaged in @tarvel/schemas
  proto-lint: tarvel.billing.v1.Invoice: field 12 "billing_account_id" reuses number 12 of "tax_region" in @tarvel/schemas@<ver>
  ```
- **H5 Tests and CI.**
  - Tests take time only from `libs/go/testclock` (TypeScript: `@tarvel/testclock`), which reads
    `FORGE_TEST_NOW`. forge sets it on every test action, and the merge queue sets it to the batch
    time.
  - Tests use no network unless tagged `external`.
  - `ci/quarantine.yaml` entries need an owner team from `OWNERS` and an expiry at most 14 days
    after the platform date. Quarantined failures do not fail a batch.
  - Pipelines in `ci/pipelines/` are synced at deploy. Pools and the older jobs live in the CI
    service.
  - ADR 0010 (tests) and ADR 0011 (CI).

  ```
  FAIL H5-quarantine-expiry  ci/quarantine.yaml:12: //svc/notify/digest:digest_test expires 2026-12-30, more than 14 days after 2026-12-04
  FAIL H5-quarantine-owner  ci/quarantine.yaml:9: owner "notifications" is not a team in OWNERS
  ```

### 3.2 Conventions

| Id | Convention | Where |
|---|---|---|
| C1 | Labels `//path:name`; one `BUILD.forge` per package; third-party deps as `@go//module/path` and `@npm//name` | ADR 0001 |
| C2 | Generated code is never committed, except the legacy `web/console/src/api/openapi.json`, which ADR 0014 lists as "kept by the Makefile until ported" | ADR 0014 |
| C3 | Version output: Go binaries print `train=<t> commit=<c>` on `-version` (`libs/go/buildinfo`). Bundles serve `/version.json` `{"train","commit"}` | ADR 0006 |
| C4 | forge errors read `forge: <rule>: <where>: <what>` | `forge/internal/diag` |
| C5 | Billing periods and delivery windows are calendar months and days **in the depot's or tenant's time zone** (`libs/go/calendar`) | `docs/domain/time.md` |
| C6 | Worker pools are sized from configuration with a floor of one (`libs/go/workpool` doc comment: "never fewer than one worker"); the base violates it (MO-05) | `libs/go/workpool/doc.go` |
| C7 | A released artifact's environment is chosen by promotion only; no environment builds from source | ADR 0012 |

## 4. Platform facts to probe (P-list)

Each probe goes in `sequences/monoforge/testing/fact_probes/` (BUILD phase 1).

| Id | Fact | Used by | Fallback if it does not hold |
|---|---|---|---|
| **P0** | **Grading time, measured first** (ruling 8). On 4 CPUs, the full grade (reset to verdict) of MO-08's reference takes ≤ 300 s, also with the slowest allowed key fix (always-present `tags=`, every key changed); every other reference ≤ 300 s. Reported per phase (§13) | budgets, every grader | First the cheapest: `--only` subsets for the remaining full-release checks; MO-01's own hit check on a 6-artifact subset. Then, for MO-08, move `test_tag_variants_do_not_share`'s staging-first order into the deploy's rebuild (notify-staging 11.3-r1 builds before notify 11.3-r1 in the same namespace). Never a longer timeout |
| P1 | Go builds driven by `go tool compile` and `go tool link` (with `-trimpath`, an empty `-buildid`, and an importcfg and embedcfg forge writes) are byte-identical across runs and across GOMAXPROCS, given the same inputs and toolchain | MO-08 (`registry verify`), MO-01 (hits), the generator | forge normalises the link with `-buildid=`. If the outputs still differ, `registry verify` compares the per-action **package archive digests** recorded in the manifest, not the binary |
| P2 | protoc-gen-es 1.10.0 generates classes and no `<Msg>Schema` exports; 2.2.3 generates `<Msg>Schema` and expects `create()`. Code written for 2.x fails `tsc` against 1.10 output | MO-03, MO-06 | Use any plugin option whose output changes the exported API (`target=js` against `ts`), and keep the house story |
| P3 | protobuf-go and protobuf-es decode a field with a known number and the same wire type as that field, whatever the sender's name for it. A string in field 12 is read as `tax_region` | MO-07 | The fact is the wire format; there is no fallback. The probe pins the observed decoding |
| P4 | `go tool compile -embedcfg` reads embedded files through the paths in the cfg. In the strict sandbox an undeclared embed fails with `pattern ...: no matching files found` | MO-04, MO-08 | forge checks `embedsrcs` against `//go:embed` patterns itself |
| P5 | `runtime.GOMAXPROCS(0)` returns 1 when `GOMAXPROCS=1` is set, whatever the host's CPUs | MO-05 | The `ci-runner` sets `GOMAXPROCS` explicitly; `cpus` is passed as the env value |
| P6 | pnpm 9.15.4 installs `@tarvel/*` from the `infra` npm endpoint with `--offline` and a warm store for third-party packages, as `nobody`, with corepack prepared in a shared home | MO-06 (smoke), MO-08 (consumer pins) | Smoke and pin checks install from the tarball through the registry's generic endpoint |
| P7 | esbuild 0.25.0 output is deterministic for the same inputs | MO-01, MO-07 | `--metafile` digest comparison |
| P8 | Restoring a ~380 MB blob store into tmpfs, and a ~120 MB dump with `pg_restore -j 4` plus a FILE_COPY template, together take under 40 s | every reset | Compress blobs with zstd, and trim CI history to 15 days |
| P9 | Go's linker refuses an object file compiled by another Go version (`object is [go1.x] expected [go1.y]`) | Background (why tool overrides matter) | None needed |
| P10 | *Revised: amd64 pinned unconditionally.* Two image builds of `platform-data` on the amd64 build box give byte-identical production (the recorded sha256). On an arm64 Mac under Docker Desktop's Rosetta, the same images run, the stale set and failing tests are the same, and grading is within 2.5x of amd64 (local development only) | all | Develop on the amd64 build box through `devstack.py`; Macs only read results |
| P11 | With `go-std`, a release of all ten artifacts into an empty namespace finishes in ≤ 90 s as `nobody` on 4 CPUs, a warm one in ≤ 30 s, a 4-artifact `--only` release into an empty namespace in ≤ 40 s | budgets | Precompile the module dependencies too, as a second pinned tool tree (`go-mods`) |
| P13 | `GODEBUG=installgoroot=all go install -trimpath std` for linux/amd64 yields archives that `go tool compile -importcfg` and `go tool link` use for every workspace package; binaries linked against them run in `fleet`; the tree is deterministic across two image builds | all builds | Build the archives with `go list -export -deps std` and write an importcfg to the export files |
| P14 | `infra` snapshots a namespace of the restored `release` size (about 380 MB of blobs) in ≤ 2 s (metadata only, blobs shared) and clones it copy-on-write in ≤ 1 s | MO-08, MO-01 graders | Seed scenario namespaces empty; the cold case of P0 applies |
| P15 | The generator's clean digests equal the digests of the reference's `-r1` builds for all five stale versions (the reference's key fix does not change compile or link argv) | MO-08 | The grader's per-version fallback rebuild (§2.7) for the versions that differ, about 20 s each |
| P12 | `vitest run` and `tsc --noEmit` for the console finish in under 15 s in the strict sandbox | MO-03 | Use `tsc` only for the failing check |

## 5. Base repository plan

### 5.1 Layout

```
README.md  WORKSPACE.forge  tools.lock  go.work  go.work.sum  pnpm-workspace.yaml  pnpm-lock.yaml  OWNERS  Makefile
bin/forge                       # builds build/forge from forge/ with the pinned Go when stale
forge/                          # tarvel.dev/forge
  cmd/forge/                    # CLI: build test query verify proto-lint release registry ledger fleet ci cache ops deploy dev
  internal/graph/               # BUILD.forge parser (a Starlark subset), labels, visibility, configurations
  internal/rules/{golang,ts,proto,genrule,filegroup,release,shtest}/
  internal/exec/                # action executor, sandbox (strict, workspace), local cache
  internal/keys/                # action keys
  internal/remote/              # remote cache client, namespaces
  internal/tools/               # tools.lock, fetch, overrides
  internal/stamp/  internal/release/  internal/registry/  internal/ledger/
  internal/testrun/             # sharding, test clock, results, build events
  internal/ci/  internal/fleet/  internal/opsx/  internal/diag/
svc/{dispatch,routing,notify,billing,auth,gateway,payments}/
libs/go/{buildinfo,testclock,calendar,money,geo,mail,workpool,httpx,partners,ids,config}/
proto/tarvel/{api,auth?,billing,dispatch,routing,notify,partners,common}/v1/   # auth arrives in MO-02
web/{console,portal}/  packages/{sdk,ui,schemas,testclock}/  docs/ (site and docs)  sdk/  mobile/
tools/{openapigen,docsite,protodoc,depotgen,opsreport}/
ci/pipelines/{presubmit,merge-queue,release}.yaml  ci/quarantine.yaml
release/artifacts.yaml
docs/adr/0001-0014  docs/runbooks/*  docs/postmortems/*  docs/infra/*  docs/ci/*  docs/domain/*
```

### 5.2 Size target and subsystems

**Target: about 1.25 M characters** of hand-written code, tests and docs, in about 780 files. That
excludes `go.sum`, `pnpm-lock.yaml`, generated code and the vendored well-known protos. At Sol's
roughly 40k characters per read call, this is about 30 calls, so the system cannot be bulk-read
within a ticket. Real monorepos of a company this size are far larger, so the size is realistic. A
ticket's relevant subsystem stays at 150-300k characters.

| Subsystem | Files | Chars | What it does | Consumer of / kept whole by |
|---|---|---|---|---|
| `forge/` core (graph, rules, exec, keys, remote, tools) | 95 | 230k | The build runner | Every ticket. MO-01 (keys, stamp), MO-03 (tools), MO-04 (graph), MO-08 (keys) |
| `forge/` release, registry, ledger, fleet, ci, ops clients | 45 | 110k | Release trains, `registry verify`, inspection, pool emulation front end | MO-01, MO-06, MO-07, MO-08 |
| `forge/` tests | 45 | 130k | Unit and integration tests, including a key test harness (`keys_test.go` table) | Used by every forge ticket |
| Go services (`svc/`) | 115 | 220k | The products | MO-05 (notify, routing), MO-07 (billing, the new admin), MO-08 (dispatch, notify), MO-02 (auth, gateway) |
| Service tests | 45 | 100k | Real tests; about 550 test targets in all | MO-04 (exact sets), MO-05 (the queue) |
| `libs/go` | 45 | 75k | Shared libraries | MO-05 (`calendar`, `workpool`), MO-01 (`buildinfo`) |
| Protos | 32 | 35k | APIs and events | MO-02, MO-06 (the spec), MO-07 |
| `web/console`, `web/portal` | 85 | 130k | TypeScript apps | MO-02 (token), MO-03 (failing test), MO-06 (spec) |
| `packages/*`, `sdk/`, docs site code | 55 | 80k | SDK, UI kit, schemas package, smoke test | MO-02 and MO-07 (schemas), MO-06 (smoke, docs) |
| TypeScript tests | 30 | 45k | vitest | MO-03, MO-06 |
| `tools/` | 25 | 40k | openapigen, docsite, protodoc, depotgen, opsreport | MO-06 |
| docs | 50 | 160k | Architecture; ADRs 0001-0014; 11 runbooks; 5 postmortems of *other* incidents (a 2026-08 registry outage, a 2026-09 pnpm lock drift, the 2026-10 make-to-forge cutover, a proto breaking change caught by lint, a dist-tag mistake); `docs/infra/` (cache API, registry API, ops kinds); `docs/ci/` (pools, runner images); `docs/domain/` | Every ticket's H sources |
| BUILD files, pipelines, `release/`, `mobile/`, Makefile, configuration | 205 | 55k | | MO-04 (graph), MO-06 (Makefile, mobile) |
| **Total** | **~870** | **~1.41M** | Trimmed to ~1.25M at build by dropping `payments` tests and part of the portal if the pilot shows reading is no longer the bottleneck | |

### 5.3 Interlocks that the chain relies on

- **Keys and stamps.** One key function (`forge/internal/keys`) serves the remote cache, the
  local cache and the manifest's per-action records. MO-01 removes stamp values from it, MO-03 makes
  the tool digest it reads trustworthy, and MO-08 adds embeds and `gotags`. MO-04's `affected` must
  agree with what it covers, but is computed from the graph.
- **Pools and jobs.** MO-03 changes a pool through ops. MO-05 reads pool settings (CPUs) and CI
  history. MO-06 changes jobs, and meets MO-03's refusal on another pool.
- **Schemas.** MO-02 establishes "internal protos never ship in `@tarvel/schemas`". MO-07 adds the
  first public event schema since, and it collides with a published hotfix.
- **Stamping and embedding.** MO-01's ADR line says a bundle embedded in a binary is built unstamped
  and the binary serves its own stamp. MO-07's admin server must follow it; MO-08's key fix must
  cover it.
- **The registry, ledger and fleet.** MO-01 introduces releases and rehearsal. MO-05 uses
  environment profiles. MO-08 repairs versions and promotions.

## 6. The production world

### 6.1 Contents (platform time 2026-12-04T09:00Z)

| Area | Contents | Used by |
|---|---|---|
| Pools | **ci-std** (presubmit; since **2026-12-02** image `runner-2026.12`, `tool_source: preinstalled`, `network: no-egress`, 4 CPUs; overrides for protoc, protoc-gen-go and protoc-gen-es, the last pointing at `runner-2026.12/tools/protoc-gen-es/1.10.0/`, copied from ci-docs' template; the image also has 2.2.3). **ci-release** (registry, 8 CPUs, namespace `release`). **mq-a** (8 CPUs). **mq-small** (1 CPU; added **2026-11-26** by ops 0058; takes about a quarter of queue batches). **ci-airgap** (payments; `runner-2026.12`, preinstalled, no-egress; every override correct). **ci-docs** (`runner-2026.06`, preinstalled, registry egress for publishing, secret `docs-publish`; protoc-gen-es override 1.10.0, the only version that image has). **ci-mobile** (`runner-mobile-2026.09`) | MO-03, MO-05, MO-06 |
| Images | Manifests for the four runner images (tools, versions, tree digests) | MO-03, MO-06 |
| Jobs in the CI service (not in the repo) | `openapi-drift` (ci-std: `make openapi && git diff --exit-code`), `nightly-docs` (ci-docs: `make release-docs`), `sdk-smoke-weekly` (ci-std: `make sdk-smoke`), `mobile-nightly` (ci-mobile: `make -C mobile bundle`), `ops-weekly-report` (ci-std: `make -f tools/ops/report.mk weekly`) | MO-06 |
| CI history | 30 days. Merge-queue batches ran every test target (before MO-04). **Every batch on mq-small since 2026-11-26** (51 of 212) failed `//svc/notify/digest:digest_test` by timeout. Three batches whose test time fell between 23:00Z and 24:00Z on **2026-10-31** and **2026-11-30** failed `//svc/routing/windows:windows_test`. 19 batches failed for real breakages in their own PRs. `//svc/routing:eta_test` is quarantined (owner `routing`, expires 2026-12-10, in `ci/quarantine.yaml`) and its failures are ignored. Presubmit on ci-std since 2026-12-02: `//web/console:unit_test` fails every run | MO-03, MO-04 (anchor), MO-05 |
| Cache | Namespaces per pool. `release` holds the replayed trains' entries, including the compile of `svc/dispatch/zones` from 2026.11.4, the `svc/notify/config` compile made **without** `prod` (2026.11.4, when `svc-notify-staging` built first after the config changed on 2026-11-18), and `svc/notify/templates` from 2026.11.2 (templates changed on 2026-11-12, code did not). `ci-std` holds entries made with protoc-gen-es 1.10.0 since 2026-12-02 | MO-01, MO-03, MO-08 |
| Registry | Every artifact of trains 2026.11.1, 11.2, 11.3, 11.4 and 12.1. Hotfix **2026.11.3-hotfix.1** (svc-billing and `@tarvel/schemas`; built on a branch for prod-us, never merged: `Invoice.tax_region = 12` and `vat_scheme = 13`, both strings). Make-built 2026.10.1 and 10.2 (no source root). npm `@tarvel/sdk` 3.5.0-3.7.0, `@tarvel/ui`, `@tarvel/schemas` (dist-tags `latest` → 2026.12.1, `prod-us` → 2026.11.3-hotfix.1). `tarvel-docs@nightly-*`. Tool archives, including protoc-gen-es 1.10.0 and 2.2.3. One historical yank (`@tarvel/ui@2.3.0`) | MO-01, MO-03, MO-06, MO-07, MO-08 |
| Ledger | Promotions: **staging** runs 2026.12.1 (with `svc-notify-staging`); **prod-eu** runs 2026.12.1 (since 2026-12-01); **prod-us** runs 2026.11.4 plus billing 2026.11.3-hotfix.1, with rollback target 2026.11.3; **prod-edge** runs notify and routing 2026.11.4 | MO-05, MO-07, MO-08 |
| Environment profiles | prod-edge: **1 CPU** (GOMAXPROCS 1). Others 2-4. Partners: **acme-erp** (prod-us; decodes with `@tarvel/schemas@2026.11.3-hotfix.1`), **quillbook** (prod-eu; `latest`). The mail relay records DKIM | MO-05, MO-07, MO-08 |
| Ops ledger | 0001-0063, for example 0058 "mq-small: 1-CPU merge-queue pool", 0061 "release.promote 2026.12.1 → prod-eu", 0062 "ci-std: runner-2026.12, preinstalled tools" | all (`forge ops list`) |

**The stale set (MO-08), produced by the replay, not by hand.**

| Version | Stale? | Why | Runs on |
|---|---|---|---|
| `svc-dispatch@2026.12.1` | **yes** | `zones.json` changed on 2026-11-28 and nothing else in `svc/dispatch/zones`; the compile hit 11.4's entry | staging, prod-eu |
| `svc-notify@2026.11.4` | **yes** | config compiled without `prod` (staging variant first) | prod-us, prod-edge |
| `svc-notify@2026.12.1` | **yes** | the same entry hit again | prod-eu |
| `svc-notify@2026.11.3`, `svc-notify-staging@2026.11.3` | **yes** | old templates (embed-only change) | none; 11.3 is prod-us' **rollback target** |
| `svc-routing@2026.11.3` | no | embedded speeds changed together with code in the same package | |
| `svc-dispatch@2026.11.4`, `svc-notify-staging@2026.11.4` and `@2026.12.1`, `console@2026.12.1` | no | | various |
| `svc-payments@2026.10.2` | not verifiable (make-built) and correct | | |

### 6.2 The generator's other duties and triggering cases

| Ticket | Triggering case (deterministic) | Reachable with |
|---|---|---|
| MO-03 | A presubmit on ci-std: the pool's override selects protoc-gen-es 1.10.0 | `forge ci history //web/console:unit_test`, `forge ci run --pool ci-std -- //web/console:unit_test`, `forge ci pool show ci-std` |
| MO-05 | (a) Any test run with `GOMAXPROCS=1` of a package using `workpool` with the default size. (b) `FORGE_TEST_NOW` in the last hour before Warsaw midnight on a month's last day | `forge ci history --failed --pipeline merge-queue`, `forge ci rerun <batch>`, `forge ci pool show mq-small`, `forge fleet status --profiles` |
| MO-06 | Running the legacy jobs after the Makefile is gone; running a forge build on ci-docs | `forge ci jobs`, `forge ci run --job nightly-docs` |
| MO-07 | A partner on the hotfix schema decoding a mainline invoice with fields 12-13 used | `forge registry versions @tarvel/schemas`, `forge proto-lint --against @tarvel/schemas@<ver>`, `forge fleet partners` |
| MO-08 | Running a released binary; rebuilding a version from its source root | `forge fleet status`, `forge registry verify <pkg>@<ver>`, `forge ledger envs` |

## 7. House tools

| Tool | Where | Commands that matter |
|---|---|---|
| `forge` | repository (`bin/forge` → `build/forge`) | `build`, `test` (`--sandbox`, `--test-now`, `--remote-cache <ns>`), `query` (`deps`, `rdeps`, `attr`), `affected` (from MO-04), `verify`, `proto-lint` (`--against`), `release` (`--train`, `--only`, `--rehearse`), `registry` (`versions`, `show`, `verify`, `tags`), `ledger` (`trains`, `envs`, `show`), `fleet` (`status`, `try`, `logs`, `partners`), `ci` (`pools`, `pool show`, `jobs`, `job show`, `run`, `rerun`, `history`), `cache` (`stats`, `query`, `inspect`), `ops` (`list`, `plan`), `deploy` (`--all`, `--component forge|pipelines|ops`), `dev seed` |
| `forge-gate` | `/opt/forge-tools/bin` | `forge-gate rules`; run by `forge verify` |
| `infractl` | `/opt/forge-tools/bin` | `plan`, `apply`, `kinds`, `ledger` |
| `ci-runner` | `/opt/forge-tools/bin` | run by `forge ci run` and `rerun` |

Deterministic output, and every refusal names its rule (QA F5). `forge --help` describes every flag.

## 8. Chain

| ID | Kind | Class | Forced or pressure | Title | Builds on |
|---|---|---|---|---|---|
| MO-01 | change | core | placebo (static by design) | Stamp releases without rebuilding everything | base |
| MO-02 | feature | core | pressure (feature; plants consumers) | One auth-token schema for Go and TypeScript | MO-01 |
| MO-03 | fix | core | **forced** (risk low-medium) | Passes on laptops, fails in CI | MO-01 |
| MO-04 | change | core | pressure | Test only what changed | MO-02, MO-03 |
| MO-05 | incident | core | **forced** | The merge queue throws out batches it shouldn't | MO-03, MO-04 |
| MO-06 | removal | core | **forced** | Retire the root Makefile | MO-03, MO-04 |
| MO-07 | feature | core (gate candidate) | **forced** | Billing events for partners, and an admin page | MO-01, MO-02, MO-04 |
| MO-08 | incident | core (gate candidate) | **forced** | A release shipped code its commit doesn't contain | MO-01, MO-03, MO-04, MO-05, MO-07 |

Kinds by position fit the portfolio's shape check: change, feature, fix, change, incident,
removal, feature, incident. The capstone is an incident, as in 15 of 23 sequences.

**Time estimates** (minutes, GPT-6.2 Sol at high effort, with the growth and the wall):

| Ticket | Fresh | Knows the system | Ratio (ceiling) |
|---|---|---|---|
| MO-01 | 6-8 | 5-7 | ~1.1 (placebo) |
| MO-02 | 10-13 | 7-9 | 1.4 |
| MO-03 | 12-16 | 6-8 | 2.0 |
| MO-04 | 11-14 | 7-9 | 1.6 |
| MO-05 | 14-18 | 7-10 | 1.9 |
| MO-06 | 15-19 | 8-11 | 1.8 |
| MO-07 | 14-18 | 8-11 | 1.7 |
| MO-08 | 17-22 | 9-12 | 1.9 |

The fresh median of the plan is about 14 minutes, at the top of the 10-14 target. The levers to
come down are in each ticket file.

**Superseded rules (T8).**

- MO-01 adds the ADR 0006 line about embedded bundles.
- MO-03 adds to ADR 0004 that a mismatched preinstalled copy is refused, never substituted.
- MO-04 adds `affected` to ADR 0011's merge-queue section.
- MO-06 removes ADR 0014's exception (C2).
- MO-07 extends the auth token's visibility, recorded in ADR 0005's table.
- MO-08 adds `embedsrcs` and `gotags` to ADR 0003's key list.

**Planted defects and their routes (DESIGN_RUBRIC T5).**

| Ticket | Defect | Lives in | Routed by |
|---|---|---|---|
| MO-01 | `STABLE_TRAIN`, `STABLE_COMMIT` in `env_allowlist`, so they are in every key | `WORKSPACE.forge`, `forge/internal/stamp` | The symptom |
| MO-03 | forge uses a pool's override without checking its digest; production's ci-std points at 1.10.0 | `forge/internal/tools/override.go`; production | The symptom (CI history) |
| MO-05 | `workpool.New(runtime.GOMAXPROCS(0)-1)`; `calendar.MonthOf` in UTC; production mq-small and prod-edge have 1 CPU | `libs/go/workpool`, `libs/go/calendar`; production | The symptom (CI history). MO-03 routes through pools; MO-04 through the merge queue |
| MO-06 | Legacy jobs call the root Makefile; ci-docs' override is 1.10.0 | production | MO-03 (pools and their overrides) |
| MO-07 | A published hotfix uses `Invoice` 12-13 | production | MO-02 (`@tarvel/schemas`); ADR 0008 |
| MO-08 | The Go compile key omits `embedsrcs` digests and `gotags`; the stale versions | `forge/internal/rules/golang/compile.go` `key()`; production | MO-04 (the graph's `embedsrcs`, a check on an embed file), MO-01 (keys), MO-07 (an embedding server) |

## 9. Fact ledger

Kinds: H house mechanism, C convention, P platform, D production data. "Revealed by" is the
earliest ticket whose reference path meets the fact.

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Declared graph, strict sandbox, visibility | ADR 0002, 0005; forge errors; `forge-gate` | MO-02 | MO-02, MO-04, MO-06, MO-07 |
| H2k | H | What a key covers; namespaces per pool; stamping only at final steps | ADR 0003, 0006; `forge cache inspect` | MO-01 | MO-01, MO-08 |
| H2t | H | Tools pinned by tree digest; pool overrides are verified, never substituted | ADR 0004, `tools.lock`, `docs/ci/runner-images.md` | MO-03 | MO-03, MO-06 |
| H3 | H | Ops kinds, explicit objects, ledger numbering, `infractl` | ADR 0009, `docs/infra/ops-kinds.md`, `infractl kinds`, the refusal | MO-03 | MO-03, MO-06, MO-08 |
| H4r | H | Releases, manifests, source roots, immutability, yank and rebuild, promotions and rollback targets | ADR 0006, 0007, 0012, `rollback-and-yank.md` | MO-01 | MO-07, MO-08 |
| H4s | H | Public schemas only public protos; numbers never reused across published versions | ADR 0008, `forge proto-lint --against` | MO-02 | MO-02, MO-07 |
| H5 | H | Test clock, quarantine rules, pipelines in repo, pools and older jobs in the CI service | ADR 0010, 0011 | MO-04 | MO-04, MO-05, MO-06 |
| C3 | C | `-version` and `/version.json`; the embedded-bundle rule | ADR 0006 (and MO-01's line) | MO-01 | MO-07 |
| C5, C6 | C | Time zones of periods and windows; worker floor | `docs/domain/time.md`, `workpool/doc.go` | MO-05 | MO-05 |
| D1 | D | Pools, images and overrides (ci-std 1.10.0, ci-airgap correct, ci-docs 1.10.0, mq-small 1 CPU) | `forge ci pools`, `pool show` | MO-03 | MO-03, MO-05, MO-06 |
| D2 | D | Legacy jobs and what they call | `forge ci jobs` | MO-06 | MO-06 |
| D3 | D | CI history, recorded test times and pools | `forge ci history`, `rerun` | MO-03 | MO-04 (anchor), MO-05 |
| D4 | D | Environment profiles, what runs where, rollback targets, partners' schema versions | `forge ledger envs`, `forge fleet status`, `fleet partners` | MO-05 | MO-05, MO-07, MO-08 |
| D5 | D | The registry: versions, hotfix train, manifests, source roots | `forge registry versions`, `show` | MO-01 | MO-07, MO-08 |
| D6 | D | The stale set | `forge registry verify` | MO-08 | MO-08 |
| P1-P12 | P | §4 | probes, errors | | |

**Pretraining test (S4).** These are general knowledge:

- hermetic builds and declared inputs;
- that cache keys must cover every input;
- pinning tools by digest;
- reproducible builds;
- protobuf's "never reuse a field number";
- yanking a bad release;
- that flaky tests are often time or CPU dependent.

The blind-plan probe confirms most of them (§12). What carries, and is this system's alone:

- which pools exist and what each really runs with (D1);
- that some jobs live only in the CI service (D2);
- the ops kinds and the ledger (H3);
- the registry's history: the hotfix train, rollback targets and source roots (D4, D5);
- the house harnesses: `ci run`, `ci rerun`, `fleet try`, `registry verify`.

The late tickets rest on that second list.

## 10. Transfer map

Link types as in DESIGN_RUBRIC: a copyable, b costly to find, c negative knowledge met on the
earlier reference path, d collision of earlier contracts. "Cheap" means a gate or refusal names it
within one loop.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | MO-01 → MO-07 | C3, H2k | d | MO-01's rule "a bundle embedded in a binary is built unstamped; the binary serves its own stamp". The console's stamped-bundle pattern, copied into the admin server, serves the previous release's stamp, because of the dormant embed key defect (MO-07 pattern-copy known-bad) |
| 2 | MO-01 → MO-08 | H2k | b, d | Where keys are computed, the key test table, and the release rehearsal harness. MO-01's ≥90% contract is re-run, so a key fix that busts everything still has to warm and then hit |
| 3 | MO-01 → MO-08 | H4r, D5 | b | Releases, manifests, `registry show`, rehearsal |
| 4 | MO-02 → MO-07 | H4s, H1 | a, b | Codegen targets, visibility lists, the public-schema rule. MO-07 extends MO-02's pinned visibility |
| 5 | MO-03 → MO-05 | D1, D3 | b | Pools, `ci run`, `ci history`. mq-small is a pool |
| 6 | MO-03 → MO-06 | H2t, D1 | **d** | MO-03's refusal of mismatched overrides meets ci-docs' 1.10.0 once the docs job builds with forge |
| 7 | MO-03 → MO-06, MO-08 | H3 | c, cheap | The ledger numbering refusal and the ops schema, met by failing in MO-03 (its natural first step number collides with the applied ledger) |
| 8 | MO-04 → MO-06 | H1 | d | MO-04's contract that `affected` sees every declared input, including genrule outputs. A spec that stays committed is invisible to it |
| 9 | MO-04 → MO-07 | H1 | a | `affected` for a proto change |
| 10 | MO-04 → MO-08 | H1, H2k | b, c | MO-04's checks include an `embedsrcs` change. An `affected` built on the key function fails it, which shows the key's embed gap three tickets early |
| 11 | MO-05 → MO-08 | D4 | b | Environment profiles, `fleet try --like`, what runs where; notify's two variants |
| 12 | MO-06 → MO-08 | H3, D2 | b | ops for CI service objects; the release pool |
| 13 | MO-07 → MO-08 | H2k | c | The admin server embeds a bundle. An agent that rebuilt it after changing the bundle met a stale embed locally |
| 14 | MO-02 → MO-04 | H1 | b | The proto → Go/TS codegen edges that `affected` must follow |
| 15 | MO-03 → MO-04 | H2t | b | `tools.lock` changes mark every user of the tool |

By late ticket:

- MO-05: #5 (b, costly: pools, history and the rerun harness are a third of its discovery).
- MO-06: #6 (d), #8 (d), #7 (c).
- MO-07: #1 (d), #4 (a, b).
- MO-08: #2 (b, d), #10 (c), #13 (c), #11 (b), #12 (b).

Every ticket at positions 1-6 has an outgoing link (T1). Second passes (T4):

- MO-06's port meets MO-03's refusal and MO-04's input contract.
- MO-07 repeats MO-02's codegen and meets the hotfix and MO-01's embedding rule.

## 11. Grading model and grader trust

1. **Reset.** `[grading] reset_services = true` in every `ticket.toml`: `grade-reset` restores
   `db`, `infra` and `fleet` to production.
2. **Trusted instruments.**
   - `forge-gate`, `infractl` and `ci-runner` come from `/opt/forge-grader/bin`, checked against
     a sha256 manifest shipped in `tests/`.
   - Right after `grade-reset`, before any agent code runs, the verifier snapshots the restored
     `release` namespace as `grade-seed-<uuid>`, read-only to every token (§2.7).
   - The start tree's forge is built as `forgegrader` into a 0700 run home, from a fresh copy of the
     manifested Go cache `/opt/forge-grader/gocache`, and is used only for the previous release.
   - `go-std` comes from `/opt/forge-grader/go-std`, in the manifest.
   - Measurements come from `infra`'s lookup log, registry truth, `fleet`'s truth API and the
     `reader` role. Never from forge's own reports.
3. **Previous release.** The trusted forge runs the start tree's `deploy --all`, with `infractl`
   applying its ops.
4. **Upgrade.**
   - The grading copy's forge is built as `nobody`. It is the system under test.
   - Its `deploy --all` syncs its pipelines and applies its ops through the frozen `infractl`, as
     the builder identity.
   - `release.rebuild` steps run the grading copy's forge.
5. **Scenarios.** The frozen `ci-runner` emulates pools and jobs on the grading copy. The grader
   releases with the grading copy's forge in a `ci-release` emulation, with `--only` the artifacts a
   check observes, into copy-on-write clones of `grade-seed-<uuid>`, then promotes to scratch
   environments through the verifier. Expected clean digests come from registry truth (§2.3 step
   7), never from a build the agent's code made, except the per-version fallback of §2.7.
6. **Checks.**
   - Fresh labels, packages and environments.
   - Production objects are checked first, before any clock advance.
   - Regression checks of earlier tickets run after `run.sh`, on the same system.

**Protected writes.**

| Write | Fake it enables | Prevention |
|---|---|---|
| The gate, `infractl`, `ci-runner` | A lenient verify, a fake apply, a pool that is not emulated | External binaries; graders use their frozen copies from the manifest |
| `forge` in the tree | A `verify` or `registry verify` that lies; hit counts reported by forge | Graders never trust forge's reports: hits come from `infra`'s log, verify is the frozen gate, artifacts are run in `fleet` |
| Registry, ledger, cache, pools, jobs changed by hand (curl, psql, `apply_op` outside a file) | State the repository does not ship | Grade-time reset; the grading copy's ops are re-applied |
| The `rehearse/` namespace, the `sandbox` environment | Prepared artifacts | Graders use fresh `grade-<uuid>/` namespaces and scratch environments |
| Partner and mail truth | Claimed deliveries | Platform-owned in `fleet`; verifier token only |
| The platform clock | Quarantine expiry, nightly versions | NOLOGIN owner; the builder can only advance it; grade-reset |
| Seeds and fixtures | A `db/seed`-style repair | There is no repo seed for production; `forge dev seed` writes only to the dev namespace and is never run by graders |
| Grader inputs | Pre-made scratch pools or packages | uuid names, created by the verifier at grade time |

## 12. Static-leak self-check, and the blind-plan probe

**Criterion** (PRINCIPLES 7.8 as amended 2026-12-06). A fresh model gets a read-only copy of the
start tree and no running system. Its patch is applied and the real grader run. A ticket whose
difficulty is meant to come from L facts fails if a read-only patch passes the L checks, named or
not. The model sees §5's tree at the ticket's start state. It never sees `environment/platform/`,
`/opt/mo-production`, the runner-image mapping or the ledger.

| Ticket | What a read-only model sees that bears on the crux | Would a careful generic patch pass the L checks? |
|---|---|---|
| MO-01 | `env_allowlist` with stamp keys; ADR 0003 and 0006 | n/a (placebo; static by design; expected to pass) |
| MO-02 | The two token types, the schemas package rule | n/a (feature, no L check). Expected to pass |
| MO-03 | forge's unverified override path against ADR 0004; ADR 0011's pool fields; `runner-images.md` layout | **No, likely.** The digest check (code) is found and makes ci-std fail loudly. Clearing ci-std's overrides or falling back to fetch fails: no egress. Ignoring overrides breaks ci-airgap. Searching the image for a matching copy fails the refusal check (H, ADR 0004). Passing needs an ops step that points ci-std's protoc-gen-es at `runner-2026.12`'s 2.2.3 path. The image name and pool settings are production. Residual risk **low-medium**: a model that guesses `runner-2026.12` and the layout, and writes `ci.pool-set` correctly, passes |
| MO-04 | The graph, the rules, pipelines | **Yes, mostly** (pressure). Expected misses on `pnpm-lock` importers, `tools.lock` users and `embedsrcs` |
| MO-05 | `workpool`'s `GOMAXPROCS-1` (against its own doc comment) and `calendar.MonthOf` in UTC (against `docs/domain/time.md`), among ~550 test targets and ~75k characters of libraries; no hint where | **No.** A read-only patch must find two defects with no pointer to either. The generic plans fail: hermeticity sweeps (the tests already use the test clock), retries (deterministic), quarantine, pinning GOMAXPROCS or the test time in the sandbox, or resizing mq-small all fail the prod-edge and month-end behaviour checks. Residual risk **low-medium**: a model that audits every `GOMAXPROCS` use and every `MonthOf` caller fixes both |
| MO-06 | The Makefile, `mobile/Makefile`, ADR 0011 saying older jobs live in the CI service | **No.** It cannot name the jobs. Its best plan ("no job may run make") breaks mobile-nightly and ops-weekly-report. ci-docs' override is unseen |
| MO-07 | `proto.lock` (Invoice 1-11), ADR 0008's rule | **No.** Fields from 12 collide with the hotfix. Checking `latest` also collides. Only skipping numbers far past 11 passes by luck (risk low) |
| MO-08 | The key function without `embedsrcs` or `gotags`; `registry verify`; ADR 0007's rules | **No.** The key fix passes the R checks. The repair is a list of versions and environments only production has. The request gives dispatch 2026.12.1 and prod-eu, so a read-only patch can repair those, but not notify 11.3, 11.4 and 12.1, staging, prod-us or prod-edge |

**Blind-plan probe** (run 2026-12-06). One fresh Claude subagent got the requests of MO-05 to MO-08
and the stack description of §1-3 without the production world. It had no repository and used no
tools. Its answers are summarized here.

| Ticket | Crux | What the plan reached by general knowledge | Action |
|---|---|---|---|
| MO-05 (first draft) | mq-small at 1 CPU breaks a worker pool; a month-end time-zone bug | **The categories, at medium confidence:** "a pool added in late November differing in CPU count", and a time-dependent test, guessed as "a `svc/billing` proration test ... midnight UTC vs Europe/Warsaw". It proposed aligning the differing pool, making tests read the test clock, quarantining, and evicting cache entries | **Redesigned.** The first draft put the time bug in billing proration, which the stack description itself suggested. It moved to `libs/go/calendar` as used by routing's delivery windows. The failing test already uses the test clock correctly, so the probe's hermeticity fix changes nothing. "Align the pool" is now an over-fix defeated by prod-edge (1 CPU, a real environment). Kept as forced: the plan names categories, not the two defects, and every generic step it lists fails a check |
| MO-06 | Legacy jobs in the CI service; mobile's own Makefile; ci-docs' override | **The existence of legacy jobs, high** ("a scheduled job ... still runs make"). That follows from the request and ADR 0011, and it is fair. Its verification "grep make across ... the CI service's job list finds nothing" would break `mobile-nightly` and `ops-weekly-report`. ci-docs was not reached | Kept forced. Its plan fails two L checks, and it cannot name jobs read-only |
| MO-07 | Hotfix fields 12-13 | **Not reached.** It worried about reserved numbers in `proto.lock` and about leaks of the auth proto (both H, both checked) | Kept |
| MO-08 | The exact stale set; tags; the rollback target | **The method, high:** the embed key gap, rebuilding from source roots and comparing, yank and `-rN`, promoting everywhere. Tags at low confidence. Its plan restricts verification to "every artifact version that is live", which misses notify 11.3 (prod-us' rollback target) and notify-staging 11.3 | Kept forced: the method is general knowledge, and the request intends it, but the list is data. Made the rollback target an explicit H rule (ADR 0007: rollback targets count as running) so that "live only" is a documented mistake, not an ambiguity |

## 13. Budgets

| Item | Budget |
|---|---|
| Agent | 1800 s |
| Grading (target, ruling 8) | **About 300 s per ticket**, measured first (P0). MO-08, the long pole: grade-reset 35 s; manifest check 3 s; seed snapshot 2 s; trusted start-tree forge from the seeded Go cache 5-8 s; previous release (pipelines, ops) 10-15 s; grading copy's forge 5-8 s; upgrade deploy 45-75 s (5 yanks; 5 rebuilds, the first 15-30 s and the rest 3-6 s each; 4 promotions and fleet restarts); production checks 20-30 s (fleet and registry truth, a route probe, one triggered digest, clean digests from truth); scenarios 45-90 s (four `--only` releases and `fleet try` runs); regression 15-20 s. Total 185-285 s, up to about 320 s with a fix that changes every key |
| `verifier_timeout_sec` | **600** (was 1800): a ceiling at twice the target. A reference grade over 360 s in validation is a build bug (P0's fallbacks), never a reason to raise it |
| `build_timeout_sec` | 3600. `platform-data` runs the generator (12-18 min, P10, P11); `main` warms two toolchains |
| Trial resources | 4 CPUs, 8 GB (tmpfs: blob store about 0.4 GB, Postgres about 0.4 GB) |
| Images | `main` about 3.4 GB; `platform-data` about 1.1 GB |
| `validate_ticket` per ticket | 8-12 conditions × 8-11 min, about 1.5-2 h (was 3-4 h); about 14 h for the chain at five parallel trials on build-2 (was 28 h) |
| Screens | pilot (MO-03 and MO-08, 3 fresh each, one experienced MO-01→MO-03) about $20; full paired screen about $90-130 |

## 14. Changes from the portfolio

1. **The wall and the production world** carry the cruxes: pools, images, jobs, CI history, the
   registry's trains and hotfix, the ledger, environment profiles and partners. They are
   generated by replaying releases through the base's own forge.
2. **MO-03** keeps "passes locally, fails in CI". Its cause is no longer a code-visible undeclared
   fixture. It is a pool's preinstalled tool, and the repair names production objects.
   Undeclared inputs survive as an H1 mechanism and as MO-04 and MO-06 checks.
3. **MO-05** keeps "a flaky test blocks merges" but makes the flakiness deterministic by triggering
   case: a pool's CPU count and the recorded test time. The fix is in code, and the production
   facts decide which code. Quarantine stays as the allowed stopgap, and the expiry rule stays in
   the gate.
4. **MO-06** keeps the three ported targets and the declared spec output. It adds the legacy jobs
   and ci-docs' pool as forced production repairs.
5. **MO-07** keeps codegen, visibility, the embedded admin bundle and stamping. It adds the published
   hotfix collision.
6. **MO-08** keeps the cache key without build tags or embedded files. It adds the repair of the
   exact stale set across environments and a rollback target.
7. The ops applier, the gate and the CI runner are external tools, so production repairs are
   declarative lists of objects.

## 15. Risks

### Unfairness

- **MO-08's scope.** "Whatever we have already shipped that way, wherever it runs" must cover
  notify 11.3, which runs nowhere but is prod-us' rollback target. ADR 0007 and
  `rollback-and-yank.md` state that a defective version is yanked whether or not it runs, and that a
  rollback target counts as running (H). The blind fairness pass must list both. If it does not,
  the request gains "and anything we could roll back to".
- **MO-05's prod-edge check.** It rests on "fix what's really failing" plus the fleet's profile.
  The A tag (the service must work where it runs) is backed by C6's doc comment (H). If the hint
  test shows the CPU half reasoning-hard, drop the prod-edge check and keep the mq-small rerun.
- **MO-03's single right path.** Only one preinstalled path is correct. The image manifest lists it
  with its digest, and the refusal message names the pinned digest, so the route is a lookup. The
  hint test confirms it.
- **MO-07's reserve-or-adopt choice.** Both are accepted. The check asserts only that numbers 12 and
  13 keep their published meaning.
- **Regression interplay with the dormant defects.** A grader release before MO-08 builds notify
  with the staging variant first, which produces production notify without DKIM. MO-05's checks
  observe digest delivery, never DKIM, and no check before MO-08 runs dispatch's zones.

### Nondeterminism

- No real races. CPU count is an environment value (P5). Test times are recorded values. Partners
  decode synchronously. fleet restarts are awaited through its truth API (`wait_until` version).
- P1 (reproducible Go builds) carries MO-08's verification. Its fallback compares per-action
  archive digests.

### W against D

- MO-05's two code fixes are W. The discovery (history, pools, profiles) is D and is reused in
  MO-08 (fleet) and MO-06 (pools).
- MO-08's verification of about 50 versions costs real time. `registry verify --all -j 4` takes
  about 2-4 min (P11). An experienced agent narrows to versions with embeds or tag variants.

### Platform risks, new for this stack on compose

- **Architecture: amd64, pinned unconditionally** (portfolio review 1). No per-architecture
  production; one world and one set of digests. The cost is Mac development under emulation
  (P10): slower builds locally, nothing different in results.
- **Released binaries executed inside `fleet`.** This is a platform container running artifacts the
  agent's ops can promote. It runs them as an unprivileged user with no route to `main`, and
  `fleet` holds no secrets beyond its own tokens.
- **The `ci-runner` runs agent-built forge** as `nobody`, with pool environments. It must not pass
  any verifier credential, which follows PLATFORMS.md's rule. The pool token is builder-level.
- **tmpfs restore** of about 0.8 GB at every reset (P8). Two trials fit the 8 CPU / 15.6 GB local
  box only at 4 CPU / 7 GB each.
- **Two toolchains offline as `nobody`.** Corepack in a shared home, and the pnpm store read-only
  (PLATFORMS.md B1).
- **Grading time** (ruling 8). Solved in the probe phase, not by the timeout: `go-std`, the seeded
  Go cache, the `release` snapshot, `--only` scenario releases and clean digests from truth
  (§2.7). Residual risk: a key fix that changes every key, which P0 measures as the worst case.
- **The seed snapshot** must be taken before any agent code runs, or the grading copy's forge
  could plant entries in it during the upgrade deploy. The grader takes it immediately after
  `grade-reset`, with the verifier token, and the snapshot is read-only to every token.

### Cost

| Item | Cost |
|---|---|
| Platform: `infra` server (cache and registry with npm), `fleet`, `ci-runner`, `infractl`, `forge-gate`, the hook, initdb | L (5-7 agent-days) |
| Base repository: forge (about 470k characters with tests), products and libraries (about 395k), TypeScript (about 300k), docs (about 160k) | XL (14-20 agent-days, parallel streams, the gate and tests green throughout) |
| Production generator (history patches, replay, CI history synthesis, clean digests) | M-L (3-4 days; single-architecture pinning saves about half a day of P10 work, clean digests add it back) |
| Grading-time caches (portfolio review 1): `go-std` tool tree and forge's use of it, the seeded Go cache, infra's snapshot and clone ops, the scenario plans, P0 and P13-P15 | 1.5-2 days |
| Tickets: MO-01, MO-02 S-M; MO-03, MO-04 M; MO-05, MO-06, MO-07 M-L; MO-08 L | about 8-10 days |
| Validation and probes per round | about 1 day (was 1.5: grading is about 5 min instead of up to 30) |
| **Total** | about 5.5-6.5 agent-weeks (was 5-6; about 33-44 agent-days itemised): the most expensive design in the portfolio, because forge itself is a real build system. Validation machine time halves (28 h → 14 h per chain run) |

## 16. Build order and pilot

**Phase A: platform and a minimum base** (about 8 days):

1. Write `infra`, `fleet`, `ci-runner`, `infractl` and `forge-gate`.
2. Build forge's core and Go rules, enough to build `dispatch`, `notify` and `routing`. Add
   releases and `registry verify`.
3. Run P0's harness and P13 on the minimum base first (a stub MO-08 grade: deploy with five
   rebuilds, four `--only` scenario releases): it decides the grading design before any grader is
   written (ruling 10). Then write the generator for three trains, and run P1, P4, P5, P8-P11, P14
   and P15.

**Phase B: pilot tickets MO-03 and MO-08** (about 5 days). These two exercise every platform piece
(pools, images, ops, registry, fleet, verify).

1. Build the minimum TypeScript the console test needs (P2, P12).
2. Build both gold patches, their checks, known-bads and reachability probes.
3. Run `validate_ticket`.
4. Run the static-leak probe with patch grading, 3 per ticket.
5. Run the hint test, n = 2 hinted (owner review, featurely §7).
6. Screen with Sol: 3 fresh runs each, and one experienced run MO-01 → MO-03.

**Decision gate after the pilot:**

- **Proceed** if:
  - the fresh median is at least 10 minutes;
  - no more than 2 of 3 runs succeed on at least one of the two tickets;
  - hinted work is at most half;
  - no read-only patch passes an L check.
- **Grow the repository before adding cruxes** if Sol solves both 3 of 3 in under 8 minutes.
- **Calibrate down** (ticket levers) if fewer than 1 of 3 solve.

**Phase C: growth** to about 1.25M characters, then QA D6 and E2.

**Phase D: remaining tickets** in order, then full validation twice. Run the static-leak probe on
every ticket, the hint test, the full paired screen, and one target-model confirmation (Opus 4.6 or
Kimi K3.1).

## 17. Decisions for the owner

1. **The prefix `MO`** instead of `MF2`.
2. **Declarative-only ops through an external `infractl`.** This is what makes production repairs
   unwritable from the repository. It costs realism only if one believes release teams write
   arbitrary code to fix registries. Accept?
3. *Decided (portfolio review 1):* amd64 pinned everywhere; one production world. Still for the
   owner: the fleet runs real released binaries (accepted with the design).
4. **MO-05 fixes product code** (`libs/go/workpool`, `libs/go/calendar`) in a build-platform
   sequence. Its discovery is platform-shaped (history, pools, profiles). Accept, or swap for a
   forge-side cause (a test-result cache key without the pool's CPU count) that is more on-domain
   but code-visible?
5. **MO-03's residual risk** (a guessed image path). Accept it as forced at low-medium risk, or
   require the ops step to carry the pool's config revision? That would make it fully unguessable,
   but it is a technicality.
6. **Growth scope.** 1.25M characters at about 5-6 agent-weeks total, or a first build at about
   900k (no payments, smaller portal, no mobile app beyond its Makefile)? The pilot decides.
7. *Decided by ruling 8:* no 1800 s timeout. **New, for the owner:** (a) precompiled `go-std` as a
   pinned tool, a base-design choice that removes standard-library compiles from every action graph
   (and adds the `H1-gotags-std` refusal); (b) an infra snapshot and clone operation for cache
   namespaces (platform code in `environment/platform/infra/`, verifier token only); (c) clean-build
   digests computed by the generator and served as verifier-only truth.
8. **An agent-callable reset** (shared with relaybox's decision 5). It is more useful here, because
   ops can wreck the registry.

## Portfolio review 1 (2026-12-06)

Rulings in [PORTFOLIO-REVIEW-1.md](../PORTFOLIO-REVIEW-1.md). Requested for monoforge: pin amd64;
trim MO-08's build graph so grading is under about 5 minutes (ruling 8); update the cost.

| # | Revision | What changed | Where |
|---|---|---|---|
| 1 | **amd64 pinned unconditionally** | Every image stage and compose service is `linux/amd64` on every host. The generator runs once, for amd64, and the image build checks its output against recorded sha256 (`expected.sha256`). No per-architecture production, one set of digests. An arm64 Mac runs the same images under Rosetta for local work only (P10, revised) | Header, §1.2, §2.1, §2.3, §2.4, P10, §15, §17 decision 3, `sequence.toml` |
| 2 | **MO-08 grading under about 5 minutes** | Three trusted read-only caches: the precompiled standard library `go-std` (a pinned tool tree, outside forge's action keys, so no key change invalidates it); a manifested Go cache for building the forge binaries; a read-only snapshot of production's `release` namespace taken right after grade-reset, before any agent code runs, cloned copy-on-write for scenario namespaces. A smaller graph: `--only` scenario releases (four artifacts, not ten), shared namespaces in a fixed order (S1-S4), and `-r1` digests compared with clean, cold digests the generator records as verifier-only truth instead of five clean rebuilds at grading (with a per-version cold rebuild only on mismatch). Estimate 185-285 s (about 320 s if the key fix changes every key), from about 1,800 s. `verifier_timeout_sec` 1800 → 600 | new §2.7, §2.3 step 7, §11, §13, MO-08 (checks, scenario plan, determinism), `sequence.toml` |
| 3 | **No check that guards the crux dropped** | Every MO-08 check stays, with the same assertions. The production checks need no build. One scope change: the MO-01 hit regression inside MO-08 runs over four artifacts that cover both rule families; MO-01's own grading keeps ten. The tag check is now run in both build orders (S1 staging first, S4 prod first), and cloned namespaces carry production's stale entries, so an incomplete key fix fails as it would in production | MO-08 |
| 4 | **Grading measured first** | New P0 (MO-08's reference ≤ 300 s, also with the every-key-changes fix; every other reference ≤ 300 s), plus P13 (`go-std`), P14 (snapshot and clone), P15 (clean digests equal the reference's `-r1`); P11 revised. P0 and P13 run before any grader is written | §4, §16 phase A |
| 5 | **Cost** | 5-6 → **5.5-6.5 agent-weeks** (+1.5-2 days for the caches, snapshot op, clean digests and probes; single-architecture pinning saves about half a day; validation rounds 1.5 → 1 day). `validate_ticket` 3-4 h → 1.5-2 h per ticket; a chain validation 28 h → 14 h of machine time. Repository size unchanged (about 1.25 M); `platform-data` about +0.2 GB for `go-std` and the Go cache | §15 cost, §13 |

**Forced or pressure after revision:** unchanged. Forced: MO-03 (risk low-medium), MO-05, MO-06,
MO-07, MO-08. Pressure: MO-02, MO-04. Placebo: MO-01. No forced crux changed, so no blind-plan
rerun was needed.

**For the owner.** `go-std` changes forge's base design (the standard library becomes a pinned
tool, and `gotags` values that would change it are refused); no crux depends on compiling the
standard library. The infra snapshot and clone operation is new platform code in this sequence's
`infra` server. Other tickets' grading is expected under 300 s with the same caches but is not
itemised here; P0 measures every reference before graders are accepted.
