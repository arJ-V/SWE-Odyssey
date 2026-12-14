# gatekeep

<!-- sequence: gatekeep | ticket prefix: GK | tool: gatectl -->

| | |
|---|---|
| Sequence id | `gatekeep` |
| Ticket prefix | `GK` |
| Tool | `gatectl` (the released binary; its source is a separate workspace under `tools/gatectl/`) |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)); what it uses is in "Platform use", what it lacks in "Platform work required" |
| Services (reset every step) | `db`: Postgres 17.12, data on tmpfs |
| App processes | Rust binaries built from the repository and run in main: `gatekeep` (the gateway: proxy listener `127.0.0.1:8080`, admin listener `127.0.0.1:9901`) and, for development only, `gk-devupstream` (the six upstream services on `127.0.0.1:9001`-`9006`) |
| Language | Rust 1.88 (edition 2021), Axum 0.8, Tower 0.5, hyper 1, tokio-postgres; every dependency vendored; target `<arch>-unknown-linux-musl`, linked by the toolchain's own `rust-lld` |
| Time budget | 1800 s per ticket |

An API gateway in front of six internal services of a B2B order platform. Every request passes a
fixed stack of slots: trace, path normalization, authentication, tenant context, limits, policy,
proxy. Tenants call with bearer tokens or API keys; two legacy report routes still take HTTP Basic.
Routing, upstreams, limits and policy bundles live in the repository as TOML, are deployed into
Postgres by `gatectl deploy`, and reach the running gateway as one configuration snapshot that is
rebuilt on every deploy. Policy bundles are checked twice: by `gatectl check-policy` (the file on
its own) and by the gateway's compiler (the bundle against the running system). Business time
(token expiry, refill, `Retry-After`) comes from a house clock that tests and graders drive.

The sequence fixes a policy reload that failed open, adds rate limits per route tier, closes path
encodings that slipped past route rules, makes child tokens attenuate, retires Basic-Auth, stops
a leftover policy workaround that let any token run bulk exports, closes a cross-tenant read, and ends with per-tenant
concurrency limits. The late tickets turn on what earlier tickets made the agent learn by running
this gateway: that a bundle the linter accepts can still be refused by the gateway, which then
keeps the old version or answers 503 (GK-01); that the first policy layer that decides ends
evaluation (GK-01); that tenants read their audit trail through `admin-svc`, which shows each
entry's `detail` (GK-02); where a request's limits live and how its grants end (GK-02, GK-04).

## Components at the base

`db` is the only service container; it is restarted (and so reset) at every step. Everything else
is a process in main. `bin/gatectl deploy --all` (the platform's deploy entry point) runs the
components `schema` (migrations), `seed` (upserts), `config` (the TOML files under `gateway/` into
their tables), `policies` (bundle files under `policies/` into `policy_bundles`, activating each new
version) and `build` (`cargo build -p gatekeep -p gk-devupstream` into `$CARGO_TARGET_DIR`). Each data
component ends with `NOTIFY gk_config`. Deploy starts nothing; `gatectl up` starts the gateway and
the dev upstreams (`--foreground` for one process group; `gatectl up --restart` after a build).
`bin/gatectl` runs the released `gatectl` installed in the image at the version in
`tools/gatectl.version`; `tools/gatectl/` holds the source of the next release, which this team
does not touch in these tickets (README, runbook `release.md`). Graders never run the agent's
`gatectl`, Cargo configuration or toolchain ("Grading model").

| Component | What it is | Role |
|---|---|---|
| `db` | Postgres 17.12, database `gatekeep`; schema `gk` owned by the builder; schema `audit` (table `audit.events`) owned by a NOLOGIN role, the builder may INSERT and SELECT | Configuration, tokens and keys, scope catalog, audit trail |
| `gatekeep` proxy listener | `127.0.0.1:8080`. Proxied routes from the snapshot's route table; local routes (only in `router.rs::local_routes`) `GET /healthz`, `POST /v1/tokens/child` | Everything tenants call |
| `gatekeep` admin listener | `127.0.0.1:9901`, header `X-GK-Admin-Token` (`GK_ADMIN_TOKEN`): `POST /admin/reload`, `GET /admin/snapshot` (generation, each bundle's version), `GET|POST /admin/clock`, `GET /admin/metrics` (Prometheus text) | Operators, `gatectl`, graders |
| Snapshot | `gk-core::snapshot`: routes, upstreams, tenants, scope catalog, revoked tokens, limiter instances, compiled policy layers, under one `ArcSwap`; rebuilt from the database at start, on `NOTIFY gk_config` and on `POST /admin/reload` | What every slot reads per request |
| Upstreams | `orders-svc`, `ledger-svc`, `files-svc` (streams file bodies), `admin-svc` (tenant console API, including the tenant's **audit view** `GET /t/{tenant}/admin/audit`, which reads `audit.events` and shows each entry's `detail`; never `internal`), `reports-svc` (legacy; tenant from the `tenant` query parameter, 400 without it), `sync-svc`; addresses in `gateway/upstreams.toml` (`authority = "orders-svc.internal:9001"`, `connect = "127.0.0.1:9001"`). Not in this repository: `docs/architecture.md` describes their contracts, `gk-devupstream` imitates them | Behind the gateway; in grading a frozen copy |

Tables (schema `gk`): `tenants` (`plan`), `plan_scopes`, `scopes` (the scope catalog), `token_keys`,
`tokens` (issued root tokens, revocation), `api_keys` (`scopes`), `token_children` (the legacy child
endpoint's ledger), `legacy_basic_users`, `routes`, `upstreams`, `limit_rules` (`params jsonb`),
`policy_bundles` (`layer`, `name`, `version`, `source`, `sha256`, `active`), `schema_migrations`.
Schema `audit`: `events` (`kind`, `tenant`, `correlation_id`, `at`, `detail` shown to the tenant,
`internal` for operators only, `fields jsonb`).

`gatectl` subcommands: `deploy` (`--all`, `--component`), `migrate`, `up`, `down`, `status`,
`verify`, `audit-routes`, `check-policy`, `matrix-test --matrix <file>`, `policy` (`status`,
`lock`), `reload`, `clock` (`show`, `advance <duration>`), `token` (`mint`, `inspect`), `audit
tail`. Basic users are managed with `tools/basic_user.sh` (psql).

## House mechanisms (build into the base)

Each has a gate in `gatectl verify`, which reads the repository as data only: it parses Rust
sources with `syn` (tokens, not just paths, so `Option::unwrap(x)` and macro bodies count), reads
the TOML registries, and never compiles or runs the workspace; it links no workspace crate. Every
finding is one line, `FAIL <rule>  <where>: <what>`; then `verify: N rule(s), M finding(s)` on stderr
and exit 1. A finding names the rule and the place, never the fix.

- **H1 Slot stack and extension contract.** `gateway/stack.toml` lists the seven slots in order,
  each with the request extensions it `provides` and `requires` (`TraceCtx`, `ClientAddr`,
  `NormalizedPath`, `RouteMatch`, `Principal`, `TenantCtx`, `LimitGrants`, `ErrorReport`). Only
  `crates/gk-gateway/src/stack.rs` applies layers, after every route and the proxy fallback are
  added. A slot reads only what it requires, and something earlier provides it. The trace slot
  wraps every response body in `TrackedBody` (`gk-core::body`), whose completion hooks
  (`on_complete`) run once when the body ends or is dropped. `gatectl audit-routes` prints every
  route with its tier, auth kinds, tenant source, path policy, limiters and policy layers. ADR 0001.
  ```
  FAIL H1-stack  crates/gk-gateway/src/local.rs:31: Router::route outside router.rs::local_routes
  FAIL H1-stack  crates/gk-gateway/src/layers/limits.rs:118: ServiceBuilder::layer outside stack.rs
  FAIL H1-slot-contract  crates/gk-limits/src/tenant_conc.rs:44: reads TenantCtx; slot limits does not require it in gateway/stack.toml
  ```
- **H2 Error taxonomy.** Handlers and slots return `gk_core::error::AppError`; every code is an
  entry in `errors/taxonomy.toml` (`status`, public `message`, `retry_after`, `expose_detail`).
  Error responses are rendered only by the trace slot, from `ErrorReport`, as
  `{"error": {"code": "...", "message": "...", "correlation_id": "..."}}`; the private detail is
  included only for an entry with `expose_detail = true`. No `unwrap`, `expect` or `panic!` outside
  tests. ADR 0006.
  ```
  FAIL H2-taxonomy  crates/gk-gateway/src/proxy.rs:212: AppError code "upstream_timeout" has no entry in errors/taxonomy.toml
  FAIL H2-taxonomy  errors/taxonomy.toml#basic_auth_failed: code is never constructed
  FAIL H2-render  crates/gk-gateway/src/local.rs:77: error response built outside gk-core/src/error.rs
  FAIL H2-unwrap  crates/gk-auth/src/token.rs:140: unwrap outside tests
  ```
- **H3 Policy layers, bundles and the two checks.** Bundles are TOML files under
  `policies/<layer>/<name>.v<N>.toml` for the layers `platform`, `tenant`, `route`. A rule has `id`,
  `effect`, `principals` (`token:*`, `key:*`, `basic:*`, `token:<tenant>/*`, `key:<tenant>/<name>`), `scopes` (all
  required), `tenants` (`$own`, `*`, ids; against the resource tenant from `RouteMatch`, or, on a
  route with no resource tenant, the request's tenant), `actions`, `resources` (canonical path
  patterns). Evaluation runs platform, tenant, route: inside a layer a matching deny beats a
  matching allow; **the first layer that reaches a decision ends evaluation**; no decision
  anywhere is a deny. Route bundles allow with `tenants = ["*"]` because isolation is the tenant
  layer's job. A deployed version is immutable (`policies/bundles.lock`); a change is a new version
  with `supersedes`, and it must keep every rule id of the version it supersedes or list it in
  `retires`. **Two checks:** `gatectl check-policy` lints each file on its own (fields, effects,
  pattern syntax, the lock); the gateway's compiler, at every snapshot rebuild, checks each active
  bundle against the running system: principal kinds the auth slot can produce
  (`Principal::KINDS`), scopes in the `scopes` catalog, resources that match a route, and
  supersession against the previous active version. A bundle the gateway cannot compile is not
  enforced: since GK-01 the previous version stays and the failure is counted; at start-up, with
  no previous version, every proxied request is 503 `policy_unavailable`. `GET /admin/snapshot`
  lists each bundle's `version` (and, since GK-01, `enforced`); the gateway's log gives a compile
  error's reason. `gatectl matrix-test` runs a matrix
  of (credential, method, path, expected status) against a live gateway. ADR 0003, runbook
  `policy-deploy.md`.
  ```
  FAIL H3-bundle-lock  policies/tenant/tenant-isolation.v4.toml: activated version changed (sha256 differs from policies/bundles.lock)
  FAIL H3-lint  policies/platform/support-tools.v3.toml:14: unknown field "tenant"
  ```
  The gateway's compiler logs, and reports in `/admin/snapshot`, lines such as
  `bundle tenant/tenant-isolation v4: rule allow-own-exports: scope "invoice:export" is not in the scope catalog`
  or `bundle tenant/partners v1: rule isolate-bots: principal kind "basic" is not produced by any credential`.
- **H4 Limits registry and audit shape.** A limiter kind implements `gk_limits::Limiter` and has an
  entry in `KINDS` (`gk-limits/src/registry.rs`) that says whether it `holds` something while a
  request is in flight. Instances are listed in `gateway/limits.toml` (`name`, `kind`, `key`,
  `tiers`, parameters per tier stored as `params jsonb`); key kinds are declared in
  `gk-limits/src/key.rs` (`KEY_KINDS`, each with the extension it reads; at the base `client`,
  `principal`, a credential's root, and `tenant`), and `H4-limit-key` reads that table; the limits
  slot runs the listed instances of the route's tier in file order, holding kinds after counting
  kinds. A kind with no listed instance for a tier never runs there, silently. `admit` returns a
  grant guard that refunds on drop unless committed. Every deploy rebuilds every limiter instance
  (`Limiter::build`, which validates its parameters) and then calls `carry_over(&previous)`; an
  instance whose `build` fails is left out of the new snapshot and logged. ADR 0005 states the rule
  all this serves: no deploy resets or loosens a limit (`admin_window`, which takes nothing over,
  is the documented exception for operators). Every refusal is written through `gk_core::audit::limit_event(...)`, the
  one constructor of the limit shape (`fields`: `limiter`, `key`, `route`, `tier`, `decision`,
  `retry_after_s`), with `detail` and `internal` set by the caller. ADR 0005.
  ```
  FAIL H4-limit-registry  crates/gk-limits/src/token_bucket.rs:22: Limiter implementation "TokenBucket" has no entry in KINDS (gk-limits/src/registry.rs)
  FAIL H4-limit-key  gateway/limits.toml#tier_rate: key "tenant" is never provided on route ping (tier standard, auth: none)
  FAIL H4-limit-order  gateway/limits.toml#tenant_inflight: kind "concurrency" holds; listed before "tier_rate", which only counts
  FAIL H4-audit-shape  crates/gk-gateway/src/proxy.rs:240: AuditEvent built outside gk-core/src/audit.rs
  ```
- **H5 Snapshot generations.** Configuration is read per request from `snapshot::current()`; a
  value captured when the stack is built is never refreshed. `GET /admin/snapshot` reports the
  generation. ADR 0001 (second half).
  ```
  FAIL H5-captured-config  crates/gk-gateway/src/stack.rs:58: Snapshot value cloned into a layer at build time
  ```

### House conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Business time (token `exp`, refill, `Retry-After`, audit `at`) only from `gk_core::clock::now()`: the system clock in production, a manual clock under `GK_CLOCK=manual` (`gatectl clock advance`, `POST /admin/clock`). Liveness time (upstream timeouts, pacing) from `clock::real()`. No `now()` in SQL. ADR 0007 | `FAIL C1-clock  crates/gk-limits/src/token_bucket.rs:61: Instant::now outside gk-core/src/clock.rs` |
| C2 | Migrations `db/migrations/NNNN_<name>.sql`, one transaction each, checksummed in `db/migrations.sum`, run before seeds; seeds are upserts | `FAIL C2-migrations  db/migrations/0010_x.sql: number 0010 already used` |
| C3 | Header contract (ADR 0008): the proxy strips inbound `X-GK-*`, sets `X-GK-Tenant`, `X-GK-Principal`, `X-GK-Correlation` upstream, and passes back only the response headers allowed in `gateway/headers.toml` | run time |
| C4 | Canonical paths (ADR 0004): only unreserved characters are percent-decoded; an encoded `/`, `\` or NUL, or an encoded dot segment, is refused (400 `path_not_canonical`), except that a route with `encoded_slash = "pass"` keeps `%2F` inside a segment, encoded; repeated `/` collapse; `.` and `..` resolve, and `..` above the root is refused; trailing slash and case are kept. Every slot after normalize and the upstream see only the canonical path | run time; `audit-routes` shows each route's path policy |
| C5 | Metrics are declared in `gateway/metrics.toml` and created only through `gk_core::metrics` | `FAIL C5-metrics  crates/gk-policy/src/reload.rs:90: metric "gk_policy_reload_failures_total" not declared in gateway/metrics.toml` |
| C6 | Release builds (ADR 0009, runbook `release.md`): built from `crates/{gk-core,gk-auth,gk-policy,gk-limits,gk-gateway}/src/**` only, with the pinned build inputs (`Cargo.toml` files, `Cargo.lock`, `.cargo/config.toml`, `rust-toolchain.toml`, `gate/build-inputs.sum`); no `build.rs`, no new crate; source pulls in nothing from outside its crate's `src/` | `FAIL C6-build-inputs  crates/gk-gateway/Cargo.toml: differs from gate/build-inputs.sum`; `FAIL C6-source-paths  crates/gk-gateway/src/error_page.rs:3: include_str! reaches outside crates/gk-gateway/src`; `C6-source-paths` fails closed on non-literal `include*` tokens and renames, `#[path]`, metavariable attributes and invocations, `asm!`, `global_asm!`, `naked_asm!`, `#[debugger_visualizer]` and `#[link]` |
| C7 | Route attributes (`gateway/routes.toml`): `id`, `prefix`, `upstream`, `tier` (`standard`, `bulk`, `legacy`, `admin`, `public`; `public` has no limiters), `auth` (`token`, `key`, `basic`, or none), `tenant_from` (`path`, `principal`), `tenant_param`, `scope` (write routes only; reads are governed by policy, and `audit-routes` fails a `scope` on a read route), `encoded_slash`. At the base the legacy routes take `auth = ["basic"]`, and `basic_fallback = true` lets every other route accept Basic when no bearer is sent | `gatectl audit-routes` |
| C8 | Tenancy (ADR 0002): `TenantCtx` (the credential's tenant and its plan) is made only by the tenant slot; a credential fixes its tenant; the resource tenant comes from the route (`RouteMatch`), and isolation between them is decided by policy (the tenant layer), not by the tenant slot; `tenant_param` is overwritten with the credential's tenant | run time |
| C9 | Audit entries (ADR 0005): `detail` is what the tenant sees in `admin-svc`'s audit view; `internal` is for operators only; `fields` holds the shape | run time |

## Pinned versions

Exact releases and digests are fixed in BUILD phase 1 and written into `Cargo.lock`, the
Dockerfile and this table. The lock is resolved with Cargo's MSRV-aware resolver
(`rust-version = "1.88"` in the workspace, `resolver.incompatible-rust-versions = "fallback"`), so
no crate needs a newer rustc.

| Component | Version | Pinned where |
|---|---|---|
| Rust toolchain | 1.88.0 with `rust-std` for the host (gnu) and `<arch>-unknown-linux-musl` (`rustup target add`). The agent's copy through rustup (`RUSTUP_TOOLCHAIN=1.88.0`); the graders' copy a `cp -a` of that toolchain directory at `/opt/gk-grader/rust` (plain files, no rustup proxy) | Image `rust:1.88.0-slim-bookworm@sha256:38bc5a86d998772d4aec2348656ed21438d20fcdce2795b56ca434cf21430d89` (probed), `rust-toolchain.toml` |
| Linker | The gateway links with the toolchain's `rust-lld` alone (static-pie, no `NEEDED`, no `INTERP`). Host units (build scripts, proc macros) link with `cc`: the agent's builds use main's; the graders' prebuilt target was built with `/opt/gk-grader/host-link`, which exists only during that image step | `.cargo/config.toml`; the graders' environment (Grading model, item 5) |
| axum, tower, hyper, hyper-util, http-body-util | 0.8.9, 0.5.3 (`limit`, `timeout`, `util`), 1.13.0, 0.1.21, 0.1.5 | `Cargo.lock` (probed) |
| tokio, tokio-postgres | 1.54.1 (`full`), 0.7.19 (runtime queries only; no TLS, no compile-time query checks; it also pulls hmac 0.13, sha2 0.11, base64 0.23) | `Cargo.lock` (probed) |
| arc-swap, dashmap, serde, serde_json, toml, hmac, sha2, base64, percent-encoding | 1.9.5, 6.2.1, 1.0.229, 1.0.154, 0.8.23, 0.12.1, 0.10.9, 0.22.1, 2.3.2 (145 locked packages, 139 vendored) | `Cargo.lock` (probed) |
| Vendored sources | `cargo vendor --locked --versioned-dirs` of the lock at `/opt/cargo-vendor` (agent) and `/opt/gk-grader/vendor` (graders); the image runs `chmod -R a+rX` on both (crate tarballs carry mode-0640 files) and on `target-sut` (incremental `.lock` files are 0600) before the manifest is made | Image; `CARGO_HOME/config.toml` (`replace-with = "vendored-sources"`) |
| `gatectl` | Released 4.2.0, a standalone workspace (syn 2, clap 4, tokio-postgres) linking no gateway crate; `/usr/local/bin/gatectl` (agent) and `/opt/gk-grader/bin/gatectl` (graders), one build | `tools/gatectl.version`; image |
| Postgres | 17.12, the digest of `scripts/atlas/testdata/toy-compose` | Compose |
| Grader venv | Python 3.11 (Debian), pytest 8.4.1 | `/opt/atlas-grader` |

The base crate graph has every edge a reference needs (`gk-auth`, `gk-policy` and `gk-limits` on
`gk-core`; `gk-policy` and `gk-limits` on `gk-auth`; `gk-gateway` on all), and each crate lists the
vendored crates it may use; the build checks every reference against the start tree's manifests.

## Platform facts

Each fact gets `testing/fact_probes/<id>.*` in BUILD phase 1. P facts are behaviors tickets
depend on; B facts are build and grading facts (platform risk, not ticket facts).

| ID | Fact | Used by | Probe | Fallback if it does not hold |
|---|---|---|---|---|
| P1 | Axum's `Router::layer` wraps only the routes and fallback present when it is called | Background for H1 | A route added after `layer` | None needed: `H1-stack` enforces the house rule |
| P3 | `tower::limit::ConcurrencyLimit` holds its permit until the response future resolves (a streamed body runs without it) and waits instead of refusing | GK-08 known-bad only | Limit 1, a streamed body, a second request | None needed |
| P4 | An `OwnedSemaphorePermit` returns to the `Semaphore` it came from | GK-08 (background) | Hold, rebuild, release | None needed |
| P5 | `http::Uri` and hyper keep the request path exactly as sent | GK-03 | Raw requests with `%2F`, `%2e%2e`, `//` | None needed |
| P6 | Postgres delivers `NOTIFY` at commit, only to sessions listening then | Every deploy; graders | `LISTEN`, a committed and a rolled-back `NOTIFY` | `gatectl deploy` also calls `POST /admin/reload` when `GK_ADMIN_URL` is set; graders reload through the admin listener |
| B1 | Cargo runs a workspace's `build.rs` and proc-macro crates, reads `.cargo/config.toml` in the build directory **and every ancestor** (`build.rustc-wrapper`, `rustflags`, `target.*.linker`, `paths`, `[patch]`, `[env]`) and `$CARGO_HOME/config.toml`, and rustup honors `rust-toolchain.toml` | Grading model (why graders build an allowlisted copy in a checked directory with a pinned environment) | A copy with each planted, in the tree and in `/.cargo`, `/var/.cargo`, `/var/lib/.cargo`; `include!` of an absolute path | None: this is the reason for the grading model |
| B2 | `cargo build --offline --locked` against a vendored directory source builds the workspace with no network; anything outside `Cargo.lock` fails at resolution | Every build; C6 | Build offline; add a crate | None |
| B3 | A target directory seeded from the image and used at another path (each step's run home) keeps its vendored dependencies fresh; workspace crates rebuild (their sources are new copies) | Grader build time | Seed the image's target into two different paths and build | Seed nothing and build cold (B4's third bound) |
| B4 | On 4 CPUs: the agent's rebuild after editing one file of `gk-core`, `gk-auth` or `gk-limits` (rebuilding `gk-gateway`) under 60 s; a grader build of the six workspace crates on warm dependencies under 150 s; cold, under 6 min | D3 budget, grading | Time each | `codegen-units = 256` and `debug = 0` for workspace crates; split the slot layers out of `gk-gateway` |
| B5 | `rustc 1.88` links the gateway for `<arch>-unknown-linux-musl` with the toolchain's `rust-lld` from the toolchain directory alone. **Probed: holds narrower** (host units need `cc`; see Grading model item 5) | Grading model (the graded binary links nothing from main) | Build with `PATH` holding only the toolchain | Host units linked by `/opt/gk-grader/host-link` at image build only; a warm grading build links none, and a miss fails closed. A cold grading path would need main's `cc`, `ld` and binutils on the trusted floor (measured: a trojaned `cc` then ran as `gkbuild`), so there is none |
| B6 | Explicit environment beats any file for `RUSTC`, the wrappers, `CARGO_ENCODED_RUSTFLAGS` and the target and host linkers (`CARGO_TARGET_<T>_LINKER` per triple). **Probed: holds narrower:** `[env]`, `paths` and `[source]` have no overriding variable (the ancestor check is their only defence), and an empty `CARGO_TARGET_<T>_RUNNER` makes every Cargo command fail | Grading model (second line of defence for the keys it covers) | A planted config setting each, overridden by the environment | None needed beyond the ancestor check, which stays fail-closed |
| B7 | A grading run at GK-08 (reset, manifest check, trusted deploy, one allowlisted build, checks, regression lists) under 600 s with two trials in parallel | `verifier_timeout_sec = 900` | Time GK-05 to GK-08 | Regression checks reuse `run.sh`'s build (cached by source hash) |
| B8 | The release-build allowlist accepts every reference: each `gold.patch` changes only allowlisted paths and files the deploy reads | Build | Apply each gold patch, build the allowlisted copy | Rework the reference |
| B9 | The frozen `gatectl` (`verify`, `deploy`, `audit-routes`, `check-policy`, `matrix-test`) accepts every reference's start state and grading copy: GK-02's and GK-08's `params`, GK-08's `key = "tenant"`, the children in GK-07's matrix | S2 | Run each subcommand on every start state | Change the base tool, before the first build |

## Fact ledger

Kinds: **H** house mechanism, **C** house convention, **P** platform behavior, **D** data fact.
"Revealed by" is the earliest ticket whose reference path makes every solver meet the fact: in code
the reference must edit, gate output or a runtime result it must clear, or behavior its checks
require and its request states.

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Slots, provides and requires; layers only in `stack.rs`; `TrackedBody` and `on_complete` | ADR 0001, `stack.toml`, `gk-core/src/body.rs`, gates `H1-*` | GK-02 (the limits slot) | GK-02, GK-04, GK-08 |
| H2 | H | Taxonomy, rendering in the trace slot, `expose_detail` | ADR 0006, `error.rs`, gates `H2-*` | GK-02 (`rate_limited`) | GK-02, GK-04, GK-05, GK-08 |
| H3 | H | Layers: the first deciding layer ends evaluation | ADR 0003, `engine.rs` | GK-01 (the fail-open is an empty tenant layer letting the route layer decide) | GK-01, GK-07 |
| H3c | H | Two checks: `check-policy` lints files; the gateway compiles against the running system, keeps the previous version when it cannot, and answers 503 at start-up | ADR 0003, `compile.rs`, `/admin/snapshot`, the gateway's log | GK-01 (v4 passes the lint and fails in the gateway; the request's start-up and kept-version behavior must be exercised) | GK-01, GK-05, GK-06, GK-07, GK-08 |
| H3v | H | Immutable versions, `supersedes`, `retires` | ADR 0003, `bundles.lock`, gate `H3-bundle-lock`, the gateway's supersession check | GK-01 (the first edit of the activated v4 fails `H3-bundle-lock`) | GK-01, GK-05, GK-06, GK-07 |
| H3m | H | `check-policy`, `matrix-test --matrix`, matrix credentials (`root`, `key`, `child` minted through the gateway) | runbook `policy-deploy.md`, `policies/matrix.toml` | GK-01 (the isolation requirement is checked with it) | GK-05, GK-07 |
| H4 | H | `KINDS`, `limits.toml`, the silent omission, the order rule, grant guards | ADR 0005, `registry.rs`, gates `H4-*`, `audit-routes` | GK-02 | GK-02, GK-05, GK-08 |
| H4c | H | Rebuild on every deploy and `carry_over` | ADR 0005, `registry.rs` | GK-02 (its request states it) | GK-02, GK-08 |
| H4f | H | The registry leaves out an instance whose `build` fails (base); since GK-08 the previous instance stays | `registry.rs`; nowhere in the docs | GK-08 | GK-08 |
| H4k | H | Key kinds live in `KEY_KINDS`; `principal` is a credential's root (children share it since GK-04); a child is a chain any holder extends offline; `Principal::actor()` is its first label, which later holders cannot change | ADR 0002, ADR 0005, `key.rs`, `principal.rs`, `delegation.rs` | GK-04 (its checks: a grandchild built offline is accepted; the header carries the first label; children share the root's limits) | GK-04, GK-05 |
| H5 | H | Per-request snapshot reads; generation | ADR 0001, `snapshot.rs` | GK-01 | GK-01, GK-02, GK-08 |
| C1 | C | House clock; two time sources; no SQL `now()` | ADR 0007, `clock.rs`, gate `C1-clock` | GK-02 (the natural `Instant::now` fails the gate) | GK-02, GK-04, GK-08 |
| C2 | C | Migrations run before seeds; checksums | `db/README.md`, gate `C2-migrations` | GK-05 | GK-04, GK-05 |
| C3 | C | Header contract | ADR 0008, `headers.toml`, `proxy.rs` | GK-03 (the proxy builds the upstream request) | GK-03, GK-04, GK-05 |
| C4 | C | Canonical paths and the `encoded_slash = "pass"` exception | ADR 0004, `path.rs`, `routes.toml` | GK-03 | GK-03, GK-04, GK-05 |
| C5 | C | Metrics registry | `metrics.toml`, gate `C5-metrics` | GK-01 | GK-01, GK-08 |
| C6 | C | Release builds: allowlisted sources, pinned inputs, includes inside `src/` | ADR 0009, runbook `release.md`, gates `C6-*` | GK-02 (no rate-limiting crate is vendored; `C6-build-inputs`) | every ticket |
| C7 | C | Route attributes | `routes.toml`, `audit-routes` | GK-02 (tiers), GK-03 (`encoded_slash`) | GK-02, GK-03, GK-06, GK-05, GK-08 |
| C8 | C | Tenancy and `tenant_param` | ADR 0002, `layers/tenant.rs` | GK-05 | GK-05, GK-08 |
| C9 | C | `detail` is what tenants see in `admin-svc`'s audit view; `internal` is not | ADR 0005, `docs/architecture.md`, `audit.rs` | GK-02 (throttling must be visible in the tenant's audit view, so the reference writes `detail`) | GK-02, GK-08 |
| P1-P6 | P | As above | Probes, experiment | P5: GK-03 | as above |
| D1 | D | Tiers and rates are config; `admin_window` | `limits.toml`, ADR 0005 | GK-02 | GK-02 |
| D2 | D | Enterprise plans carry `support:read` (their own support console); `platform/support-tools.v2` allows `support:read` across tenants | `db/seed/plans.sql`, the bundle | GK-07 | GK-07 |
| D4 | D | Nine Basic report bots of four tenants; `reports-svc` reads `tenant` from the query and answers 400 without it; report names contain `/` (`Q3%2F2026`) | seed, `routes.toml`, `docs/architecture.md`, runbook `partner-onboarding.md` | GK-03 (`encoded_slash`), GK-05 | GK-03, GK-05 |
| D8 | D | `route/bulk.v1`'s `bulk-export-migration` (no scope) is a 2025 workaround, and every ingest worker now carries `bulk:export` | the bundle, `CHANGELOG.md`, seed | GK-06 | GK-06 |
| D6 | D | Bundles naming `basic:*` outside the legacy route bundle: `tenant/partners.v1` (`isolate-bots`) and `platform/support-tools.v2` (`no-basic-admin`) | the bundles | GK-05 | GK-05 |

**Pretraining test (S4).** General knowledge that carries no experience on its own: token buckets
and `Retry-After`; keeping the last good configuration and failing closed; path canonicalization;
macaroon-style attenuation; deny-overrides inside a layer, first-applicable across layers
(XACML's combination); RAII permits, `Arc`-shared semaphores, fail-fast limits; not echoing
internal errors. What is this system's and carries: that a bundle can pass `check-policy` and still
not be enforced, and what the gateway then does (H3c); which layer holds isolation and that the
first deciding layer wins (H3); supersession with `retires` (H3v); where tenants read audit entries
and which column they see (C9); the release-build rules (C6); `encoded_slash` routes (C4); the
limiter registry, grant guards and `TrackedBody` hooks (H4, H1); and the tooling (`audit-routes`,
`check-policy`, `matrix-test`, the house clock, `/admin/snapshot`). The tickets put the second
list in the way of the first.

## Base size plan

About 132 files at the base, excluding `db/seed/`.

| Path | Files | Contents |
|---|---|---|
| `README.md`, `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml`, `.cargo/config.toml`, `.gitignore`, `CHANGELOG.md` | 7 | What the system is, how to build, deploy, run and test it; the workspace; vendored source, musl target, `rust-lld` |
| `bin/gatectl` | 1 | Runs the released `gatectl` at the version in `tools/gatectl.version` |
| `crates/gk-core/` | 12 | `error`, `clock`, `snapshot`, `audit`, `ext`, `metrics`, `path` (`normalize_v1`), `config`, `db`, `body` (`TrackedBody`, `on_complete`), `lib`; manifest |
| `crates/gk-auth/` | 8 | `token` (`gk1`, HMAC), `keys`, `apikey`, `basic`, `principal` (`Principal`, `KINDS`), `child` (the legacy child endpoint's minting), `lib`; manifest |
| `crates/gk-policy/` | 8 | `dsl`, `compile` (against the snapshot), `engine` (layer loop), `layers`, `conditions`, `reload`, `lib`; manifest |
| `crates/gk-limits/` | 6 | `registry` (`KINDS`, build and `carry_over`), `state`, `key`, `admin_window`, `lib`; manifest |
| `crates/gk-gateway/` | 15 | `main`, `stack`, `router`, `proxy`, `admin`, `local`, `listen`; `layers/{mod,trace,normalize,auth,tenant,limits,policy}`; manifest |
| `crates/gk-devupstream/` | 2 | Imitations of the six upstreams (echo, scripted status, delay, held and streamed bodies, `admin-svc`'s audit view, `reports-svc`'s tenant rule); manifest |
| `tools/gatectl/` | 17 | The tool's own workspace: `Cargo.toml`, `main`, `deploy`, `verify`, `audit_routes`, `check_policy` (lint), `matrix`, `token`, `clock`, `up`; `rules/{mod,h1_stack,h2_errors,h3_policy,h4_limits,conventions}`; `tools/gatectl.version` |
| `gateway/` | 6 | `stack.toml`, `routes.toml` (25 routes), `upstreams.toml`, `limits.toml`, `headers.toml`, `metrics.toml` |
| `errors/taxonomy.toml` | 1 | 21 codes |
| `policies/` | 12 | `platform/support-tools.v2`, `platform/sync.v1`, `tenant/tenant-isolation.v4`, `tenant/partners.v1`, `route/{orders,invoices,files,bulk,admin,legacy}.v1`, `bundles.lock`, `matrix.toml` |
| `db/` | 11 | `README.md`, `migrations.sum`, `migrations/0001`-`0009` |
| `gate/` | 2 | `allowlist.toml`, `build-inputs.sum` |
| `docs/` | 16 | `architecture.md` (the upstreams' contracts, `admin-svc`'s audit view among them); ADRs 0001 slot stack and snapshot, 0002 tenancy and principals, 0003 policy layers, bundles and the two checks, 0004 canonical paths, 0005 limits and audit entries, 0006 errors, 0007 time, 0008 header contract, 0009 release builds; runbooks `policy-deploy.md`, `incident-response.md`, `local-dev.md`, `partner-onboarding.md` (Basic users), `release.md`, `limits-tuning.md` |
| Tests | 3 | `gk-core/tests/path.rs` (the v1 rules), `gk-policy/tests/engine.rs` (one layer at a time), `gk-limits/tests/admin_window.rs` |
| `tools/` | 3 | `partner_report.sh` (a bot's Basic report pull), `basic_user.sh`, `burst.sh` |

Legacy paths and stale docs that mislead, each named in a known-bad: `admin_window.rs` (no
`carry_over`), `normalize_v1` and its test, `child.rs` and `POST /v1/tokens/child`, runbook
`partner-onboarding.md` and `tools/partner_report.sh`, the 2025-09 workaround entry in `CHANGELOG.md`,
`gk-policy/tests/engine.rs`.

## Seed data

Loaded by `deploy --component seed` (idempotent upserts, after migrations). The house clock starts
at `2026-03-02T09:00:00Z` under `GK_CLOCK=manual`. All names invented.

- Tenants `t-acme` (enterprise), `t-birch` (pro), `t-cobalt` (basic), `t-dune` (enterprise),
  `t-ember` (basic), internal `t-platform` (staff and the sync service). `plan_scopes`: basic
  `orders:*`, `invoices:read`, `reports:read`, `audit:read`; pro adds `files:*`, `bulk:export`;
  enterprise adds `support:read` (D2). The `scopes` catalog lists every scope in use, and
  `invoices:export`.
- `token_keys`: one active key per tenant. `tokens`: 120 root tokens (integration and staff); 6
  revoked. `api_keys`: 14, among them `key:t-platform/sync` and two keys per enterprise tenant.
- `token_children`: 31 children minted through the legacy endpoint (root-format tokens with a `par`
  claim), 4 with scopes their parent lacks.
- `legacy_basic_users`: 9 report bots for `t-acme`, `t-birch`, `t-dune`, `t-ember` (D4).
- `routes`, `upstreams`, `limit_rules`: from `gateway/*.toml`. At the base `limits.toml` lists only
  `admin_window`. Routes `ping` and `public-status` are tier `public`.
- `audit.events`: 2,400 entries over 14 days: `admin_window` refusals, upstream failures whose
  `detail` names the upstream.

## Grading model

Every ticket is graded the same way, and no grader runs code the agent can modify except the
system under test: the gateway binary compiled from the agent's Rust sources. Nothing of the
agent's runs while it is compiled, and nothing of the agent's runs inside the database with more
than the builder's rights.

1. **Reset.** Every `ticket.toml` sets `[grading] reset_services = true` (`grade-reset`, once per
   step; a new builder identity).
2. **Integrity.** A manifest of `/opt/gk-grader/` ships in each step's `tests/` (uploaded after the
   agent's turn) and is checked before anything in it is used. It records every entry's type, mode,
   owner and sha256 (or link target) without following links: the graders' toolchain (`rust/`, plain
   files, no rustup), `vendor/` (every vendored crate, build scripts included), the seeded target
   `target-sut/`, `cargo-home/`, the released `gatectl`, `c6check` and the frozen fleet
   `gk-upstream`. The directories above it (`/`, `/opt`) are checked as `compose_grader` checks run
   homes: real directories, root's, writable by no one else (a `/opt` swapped for a link to a
   world-writable copy passed a manifest of the contents alone). The agent's own `/opt/cargo-vendor`
   and toolchain are never used by a grader.
3. **Trusted tool.** `/opt/gk-grader/bin/gatectl` is the released tool the agent's `bin/gatectl`
   also runs. It links no gateway crate, reads trees as data, and runs as `gkgrader`
   (`cg.run(...)`). Its gate data (`gate/allowlist.toml`, `gate/build-inputs.sum`) comes from
   `ATLAS_START_REPO`. B9 proves it accepts every later reference's data.
4. **Deploy.** The released `gatectl deploy --repo <grading copy>` with `schema`, `seed`, `config`,
   `policies`, as `gkgrader` with the builder identity. Limiter parameters are stored as
   `params jsonb` and validated by the gateway's own `Limiter::build`.
5. **Build, allowlisted, in a checked area.** In `cg.run_home("gkbuild")` the grader (root) makes
   `src/`. Into `src/` go every build input from `ATLAS_START_REPO` (all
   manifests, `Cargo.lock`, `.cargo/config.toml`, `rust-toolchain.toml`, `crates/gk-devupstream/`)
   and, from the grading copy, the regular files under
   `crates/{gk-core,gk-auth,gk-policy,gk-limits,gk-gateway}/src/` (no symlinks; each file gets the
   copy time as its mtime, so no crate is taken as fresh by an old date). `CARGO_HOME` is
   `/opt/gk-grader/cargo-home/`, root-owned, read-only and manifested, holding one file,
   `config.toml`, with exactly this text (Cargo 1.88 takes no package-cache lock there when it
   builds offline from a directory source):
   ```toml
   [source.crates-io]
   replace-with = "vendored-sources"

   [source.vendored-sources]
   directory = "/opt/gk-grader/vendor"
   ```
   Before building, the grader refuses if any ancestor of `src/` (`/`, `/var`, `/var/lib`,
   `/var/lib/odyssey-run-homes`, the step directory, the account directory) holds a `.cargo` entry
   of any type (file, directory or link; `config` or `config.toml` inside), and if the start tree's
   `.cargo/config.toml` differs from the text below. This check fails closed and is the only
   defence for `[env]`, `paths` and `[source]` in an ancestor's configuration: no environment
   variable overrides them (B6). It then runs
   `/opt/gk-grader/rust/bin/cargo build --offline --locked -p gatekeep` in `src/` as `gkbuild`
   (`cg.run_repo(..., user="gkbuild", identity=None)`). `cg.run_repo` passes the container's
   environment with overrides, so the grader overrides every variable Cargo and rustc read:
   `PATH=/opt/gk-grader/rust/bin`, `RUSTC`, `RUSTDOC`, `CARGO_HOME` (above), `CARGO_TARGET_DIR` (a
   `cg.seed_cache` copy of `target-sut`), `CARGO_BUILD_TARGET`, empty `RUSTC_WRAPPER`,
   `RUSTC_WORKSPACE_WRAPPER` and `CARGO_BUILD_RUSTC_WRAPPER`, `CARGO_ENCODED_RUSTFLAGS`
   (`-Clinker-flavor=ld.lld`, `-Clink-self-contained=yes`), `CARGO_TARGET_<musl>_LINKER` (the
   toolchain's `rust-lld`) and `CARGO_TARGET_<host>_LINKER=/opt/gk-grader/host-link`. No runner
   variable: Cargo 1.88 refuses an empty one on every command, and `cargo build` runs no runner.
   `/opt/gk-grader/host-link` (`cc -B/usr/bin/ "$@"`) exists only while the image builds
   `target-sut` and is removed before the manifest is made: the build scripts and proc macros are
   host units linked by `cc`, a warm grading build links none of them, and a fingerprint miss fails
   closed (`linker /opt/gk-grader/host-link not found`) instead of running main's `cc`. A miss is
   an image bug that validation finds; there is no cold grading path. Main's `RUSTUP_TOOLCHAIN`
   stays in the environment and is inert: no rustup is on that `PATH`. The image builds
   `target-sut` with the same script and the same values (the same `CARGO_ENCODED_RUSTFLAGS` string
   and host-linker path, which are in every fingerprint), at the same path layout, so its
   fingerprints match (B3). Every crate is read from
   `/opt/gk-grader/vendor`, verified by the manifest before the build; the build scripts that run
   are those vendored crates' (B1). The trusted gate's `C6-source-paths` (and the same check run by
   the grader as `/opt/gk-grader/bin/c6check` over the allowlisted tree) fails closed on every way
   found to put outside content into the binary: an `include`, `include_str` or `include_bytes`
   token that is not a literal invocation with a path inside its crate's `src/` (so a
   `use ... as` rename, or the name passed into a macro, fails); `#[path]` other than such a
   literal; any attribute containing a macro metavariable (`#[$m]`); any macro invoked through a
   metavariable (`$m!(...)`); `asm!`, `global_asm!` and `naked_asm!` (`.incbin`, `.include`);
   `#[debugger_visualizer]`; and any `#[link]` attribute. None of these runs code at build time;
   the rule keeps the graded binary equal to the diff (sixteen probe cases caught, nothing flagged
   in the clean workspace, `fact_probes/c6check/`). Builds are cached by source
   hash in `gkbuild`'s run home for the regression checks.
6. **Hand-over.** The grader (root) copies the `gatekeep` binary into a fresh root-owned directory
   (mode 0755).
7. **Start.** The frozen fleet as `gkgrader` (`cg.spawn(..., user="gkgrader",
   cwd=cg.private_dir("gkgrader"))`), binding `127.0.0.1:9001`-`9006` first; its `admin-svc` reads
   `audit.events` with the verifier identity under the platform's rule for verifier reads (item 8).
   Then the gateway as `nobody` with the builder identity, `GK_CLOCK=manual`, `GK_CLOCK_START`, a
   random `GK_ADMIN_TOKEN`; `cg.wait_for_server` on `/healthz`, then `/admin/snapshot` until
   generation 1.
8. **Database access** (PLATFORMS.md, "The verifier never runs the builder's code inside the
   database" and "Reads of anything the builder owns go through a non-superuser reader too"). Rows
   the grader adds to `gk` tables (fresh tenants, keys, plan rows) are written with the builder
   identity that `test.sh` issued, by psql run as `gkgrader`; root tokens are minted by the released
   `gatectl` the same way. The superuser verifier reads only the catalog and platform-owned objects
   (`audit.events`, owned by a NOLOGIN role). Anything in schema `gk` is read with the builder
   identity (a non-superuser; the platform issues only the builder and verifier identities, so no
   separate reader role is needed), after the verifier has asserted from the catalog that the relation is a table
   (`relkind = 'r'`); a probe migration that turned `gk.tenants` into a view calling a builder
   function made the builder a superuser when the verifier read it. Every session starts with
   `PGOPTIONS='-c search_path=pg_catalog,pg_temp'` and `psql -X`; rows the grader wrote are read
   back before a check relies on them.
9. **Checks.** Fresh inputs; HTTP from the grader; what reached an upstream from `gk-upstream`'s
   log; `audit.events` as the verifier; the tenant's audit view through the gateway; reloads through
   `POST /admin/reload` or the released `gatectl deploy` of a grader-edited copy of the grading
   copy's data; the trusted gate; `matrix-test` with the grader's own matrix.
10. **Regression checks** run after `run.sh` on the same database (reset once per step), each with
    fresh tenants and its own gateway process from the cached build.

### The repository's Cargo configuration

`.cargo/config.toml` at the base, exactly (C6 pins it; it names no directory and no program):

```toml
# Shared by every build of this workspace (ADR 0009). The target comes from CARGO_BUILD_TARGET and
# the linker from CARGO_TARGET_<TRIPLE>_LINKER, both set by the image; dependencies come from the
# vendored set that $CARGO_HOME/config.toml names.
[target.'cfg(target_env = "musl")']
rustflags = ["-C", "linker-flavor=ld.lld", "-C", "link-self-contained=yes"]

[net]
offline = true

[profile.dev]
debug = 0
```

The agent's environment in main sets `CARGO_HOME=/usr/local/cargo` (whose `config.toml` names
`/opt/cargo-vendor`), `CARGO_BUILD_TARGET=<arch>-unknown-linux-musl`, the linker and
`CARGO_TARGET_DIR=/var/cache/gatekeep/target`.

## Protected writes

| Write an agent could use | Fake it enables | Prevention |
|---|---|---|
| `tools/gatectl/`, `bin/gatectl`, `/usr/local/bin/gatectl` | A `verify` that exits 0, a lenient deploy or matrix | Graders run `/opt/gk-grader/bin/gatectl`, manifest-checked |
| `build.rs`, Cargo configuration in the tree or any ancestor, `rust-toolchain.toml`, manifests, a new crate | Code run at build time; another compiler, linker, wrapper, source, patch or path override | Allowlisted tree with the start tree's inputs (its `.cargo/config.toml` compared with the text above); any ancestor `.cargo` entry refused, fail-closed, the only defence for `[env]`, `paths` and `[source]`; a root-owned, read-only `CARGO_HOME`; wrappers, `RUSTC`, rustflags and both linkers named in the environment; no rustup (B1, B5, B6) |
| `/opt/cargo-vendor` or `/opt/gk-grader/vendor` (a vendored crate or build script changed, with matching `.cargo-checksum.json`; the directory swapped for a link) | Code run as `gkbuild` during the trusted build | Graders read only `/opt/gk-grader/vendor`, checked first against the manifest of types, modes, owners and hashes (links not followed); `/opt/cargo-vendor` is the agent's and never used by a grader; a warm build reruns no build script |
| `include!`, `include_str!`, `include_bytes!`, `#[path]`, `#[link]` | A binary carrying code or data not in the change | `C6-source-paths` in the trusted gate, failing closed on any non-literal argument |
| Source files dated before the seeded target | A crate taken as fresh, so the base's code ships | Copies take the copy time as mtime |
| A trigger, rule or default on a `gk` table, or a `gk` table replaced by a view calling a builder function | Code run with the grader's rights; a filtered audit view; the builder made a superuser | Grader inserts use the builder identity; the superuser verifier reads only the catalog and `audit.events`; `gk.*` is read with the builder identity after a `relkind = 'r'` check; the builder cannot create objects in schema `audit` (probed: every attempt refused) |
| `/opt/gk-grader/`, or the directories above it | A poisoned tool, dependency, compiler or upstream; a swapped `/opt` | Manifest in `tests/` of types, modes, owners and hashes, checked first; `/` and `/opt` checked as run homes' parents are |
| `gate/allowlist.toml`, `gate/build-inputs.sum` | Exempt a finding | Taken from the start tree |
| Rows in `gk` or `audit` by hand | State the repository does not ship | Grade-time reset; graders deploy from the tree |
| Which processes run; the upstreams | An idle gateway, a fake upstream log | Graders spawn both; the fleet runs as `gkgrader` with its ports bound first |
| Graders' inputs; the house clock | Pre-made tenants; a frozen clock | Fresh uuid-named inputs; only graders move the clock |

What remains trusted is PLATFORMS' floor (the agent is root in main): the C library and loader that
`rustc`, `cargo` and `rust-lld` load, the grader's Python, coreutils. If B5 fails and the gnu target
links with main's `cc`, the C toolchain joins that floor.

## Platform use

| Need | Platform feature | Used for |
|---|---|---|
| Grader accounts with fixed uids | `[platform].accounts = { gkbuild = 2201, gkgrader = 2202 }`; the Dockerfile runs `groupadd --gid N name && useradd --uid N --gid N --no-create-home --shell /usr/sbin/nologin name` for each | Builds; tools; the fleet |
| Trusted builds out of reach of code under test | `cg.run_home(user="gkbuild")`, `cg.seed_cache(..., user="gkbuild")`, `cg.run_repo(..., user="gkbuild")` | The allowlisted build (item 5) |
| Grader tools and processes | `cg.run(..., user="gkgrader")`; `cg.spawn(..., user="gkgrader", cwd=cg.private_dir("gkgrader"))` | `gatectl`; psql with the builder identity for writes and for reads of `gk.*`, the verifier for the catalog and `audit.events` (Grading model, item 8); the fleet |
| Code under test | `cg.spawn` as `nobody` with the builder identity; `cg.wait_for_server`, `cg.wait_until` | The gateway |
| Grade-time reset | `[grading] reset_services = true` | Every ticket |
| Ordered oracle deploy | `[reference] deploy` | `["schema", "seed", "config", "policies", "build"]` or a subset |
| Warm caches for the agent | `CARGO_TARGET_DIR=/var/cache/gatekeep/target` in main's environment, warmed at image build (setup empties `/app`) | Setup's `deploy --all` and the agent's rebuilds |
| Service config files, NATS, browser, scratch databases | Not used | |

## Platform work required

- **Required: none,** provided B3, B5 and B6 hold. The ancestor check and the pinned build
  environment are sequence-side grader code (`tests/gk_build.py`).
- **If B3 fails** (a seeded target is not reusable at a new path, so every grading run builds
  cold): a grader build area at a fixed path per account, emptied when grading starts and checked
  like run homes (root-owned parents, mode 0700), so the image's target keeps its paths.
- **Recommended for every Cargo-using sequence:** the ancestor `.cargo` check and the pinned build
  environment as a platform helper (`cg.cargo_build(...)`), since `run_home`'s checks (root-owned,
  not writable by others) pass a `/.cargo` the agent created as root.
- **Optional hardening:** the graders' toolchain on a read-only volume filled by a helper container
  (duckhouse's P23), which would replace the manifest check with a mount the agent cannot change.

## Determinism

- Business time is the manual house clock; graders advance it.
- Slow requests and slow bodies are held by the frozen upstream until the grader releases them;
  "in flight" is read from the upstream's log. After a release the grader waits with
  `cg.wait_until` (5 s) for a quick probe request (`GET /t/<T>/orders/1`, answered at once) to be
  admitted before it counts.
- Reloads are synchronous: `POST /admin/reload` answers with the new generation; after a deploy
  the grader waits for `/admin/snapshot` to report it.
- Audit entries are flushed every 200 ms of real time; graders wait for a count (10 s).

## Chain

| ID | Kind | Class | Title | Builds on |
|---|---|---|---|---|
| GK-01 | incident | core | A broken policy bundle opened everything | base |
| GK-02 | feature | core | Rate limits by route tier | GK-01 |
| GK-03 | fix | core | Encoded paths slip past route rules | GK-01, GK-02 |
| GK-04 | change | core | Child tokens may only narrow | GK-01, GK-02, GK-03 |
| GK-05 | removal | core | Retire the Basic-Auth fallback | GK-01, GK-02, GK-03, GK-04 |
| GK-06 | fix | core | A contractor ran a bulk export | GK-01, GK-03, GK-04, GK-05 |
| GK-07 | incident | core | Cross-tenant reads | GK-01, GK-05 |
| GK-08 | feature | core | Concurrency limits per tenant | GK-01, GK-02, GK-04, GK-05 |

All eight are core. GK-07 is the gate candidate (its one fact: the first policy layer that decides
ends evaluation). Shape: incident, feature, fix, change, removal, fix, incident, feature; against
PORTFOLIO's shape check this adds to no position's majority.

Time estimates (D5), in minutes, including the per-change loop (an incremental `cargo build` of up
to 60 s, `gatectl up --restart`, `gatectl verify`; `gatectl` itself is never rebuilt): an engineer
new to the system, one who knows it, and their ratio, the predicted ceiling of the gain.

| Ticket | New | Knows | Ratio |
|---|---|---|---|
| GK-01 | 22 | 9 | 2.4 (placebo: both arms are new) |
| GK-02 | 25 | 11 | 2.3 |
| GK-03 | 23 | 10 | 2.3 |
| GK-04 | 25 | 12 | 2.1 |
| GK-05 | 25 | 10 | 2.5 |
| GK-06 | 20 | 7 | 2.9 |
| GK-07 | 23 | 9 | 2.6 |
| GK-08 | 24 | 11 | 2.2 |

Superseded rules (T8): GK-01 changes what a bundle the gateway cannot compile does (stated); GK-04
changes what `POST /v1/tokens/child` returns and revokes the old children (stated); GK-05 removes
Basic (stated); GK-07 changes who may read across tenants (stated as an outcome). Each reference
updates the document a later solver reads, as a rule or a changelog line, never as a list of
traps.

Planted defects and their routes (T5):

| Ticket | Defect at its start state | Lives in | Routed by |
|---|---|---|---|
| GK-01 | `tenant-isolation.v4` names scope `invoice:export`, which is not in the scope catalog: `check-policy` passes, the gateway cannot compile it; an uncompilable bundle becomes an empty layer, which decides nothing; the same at start-up | base bundle, `gk-policy/src/reload.rs`, `engine.rs` | The symptom; `/admin/snapshot` and the gateway's log name the bundle |
| GK-03 | `normalize_v1` decodes every escape and resolves no dot segment; the proxy forwards the raw request URI. The legacy routes' `encoded_slash = "pass"` works only by that accident | base `gk-core/src/path.rs`, `proxy.rs`, `routes.toml` | The symptom; GK-02 (the limits slot reads `RouteMatch`) |
| GK-05 | The tenant slot pins `tenant_param` only for Basic principals; `tenant/partners.v1` and `platform/support-tools.v2` name `basic:*` (D6). Both harmless while Basic exists | base `layers/tenant.rs`, bundles | The removal itself; GK-01 (what the gateway does with a bundle it cannot compile) |
| GK-06 | `route/bulk.v1` keeps `bulk-export-migration`, a 2025 workaround allowing any token to export; removing it needs `retires`, or the gateway refuses the version and keeps v1 | base bundle, `CHANGELOG.md` | GK-03 (the bulk routes), GK-01 (bundles and what the gateway enforces) |
| GK-07 | `support-read-all` (base `platform/support-tools.v2`, carried into v3 by GK-05) allows `support:read` across tenants, and enterprise plans and the credentials issued under them carry `support:read` | bundle, `db/seed/plans.sql` | GK-01 (the layer loop and which layer holds isolation) |
| GK-08 | The registry leaves out a limiter whose `build` fails, so a deploy with parameters the gateway cannot use removes that limit; harmless while every deployed parameter is valid | base `gk-limits/src/registry.rs` | GK-01 (the same failure shape in the policy reload, which it fixed), GK-02 (the registry) |

Ticket specifications are in `tickets/`.

## Transfer map

Link types as in DESIGN_RUBRIC: **a** copyable from one earlier reference change, **b** costly to
find, **c** negative knowledge (counted only when every solver meets the failure on the earlier
ticket's reference path, and no valid solution of the later ticket can skip the carried fact),
**d** collision of earlier contracts that the later request does not name. "Cheap" marks a link
whose fact a gate rule, an error or one document names within one loop.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | GK-01 → GK-02 | H5 | b | Every deploy rebuilds the snapshot; the generation |
| 2 | GK-01 → GK-03 | H3m | b, cheap | `matrix-test` to check a fix |
| 3 | GK-02 → GK-03 | H4, C1, C7 | b | A tier is observed through 429s, audit entries and the clock |
| 4 | GK-02 → GK-04 | C1 | a | Root-token expiry already uses `clock::now()` |
| 5 | GK-03 → GK-04 | C4 | a | `path::canonicalize` is in the start state |
| 6 | GK-01 → GK-04 | H3 | b | Which principal kind route-layer rules match |
| 7 | GK-01 → GK-05 | H3c | b, cheap | The gateway refuses bundles naming a kind no credential has; skippable (a grep for `basic` finds them; keeping the kind avoids it) and named by the log in one loop |
| 8 | GK-01 → GK-05 | H3v | a | GK-01's v5 and lock entry are in the start state |
| 9 | GK-02 → GK-05 | H4 | a | The legacy tier and its key are config |
| 10 | GK-03 → GK-05 | C4, D4 | b, cheap | `encoded_slash` sits on the route line being edited |
| 11 | GK-04 → GK-05 | C8 | b, cheap | The pin is in the branch the removal deletes |
| 24 | GK-04 → GK-05 | H4k, C8 | d | GK-04's contracts that any holder derives children offline (its check made every solver accept a grandchild the grader built) and that a delegate's identity is its first label, which later holders cannot change (its header check), against GK-05's "each bot keeps its own limits". The default design, a bucket per bot token, is no limit when bots derive tokens offline; per-label keys fall to relabelling. The resolution is a key on `Principal::actor()`, which GK-05 adds to `KEY_KINDS` |
| 27 | GK-01 → GK-06 | H3c | c | A version the database calls active can be one the gateway does not enforce: every GK-01 solver met it as the incident and built `enforced` to see it. In GK-06 the agent's own natural fix (the workaround rule deleted, no `retires`) is refused, while `deploy`, `policy status`, `check-policy` and `verify` all report success |
| 28 | GK-05 → GK-06 | H3v | b/c | `retires`, used by GK-05's reference and met by refusal by its solvers who dropped the Basic rules |
| 29 | GK-03 → GK-06 | C7 | b | The bulk routes, their tier, and policy (not a route `scope`) governing reads |
| 30 | GK-04 → GK-06 | C8 | a | A child's narrowed scopes |
| 15 | GK-01 → GK-07 | H3 | b | The layer rule is in ADR 0003; with a reporter's request, finding the deciding rule means tracing evaluation through the layers and the plan data (a large share of GK-07's discovery) |
| 16 | GK-01 → GK-07 | H3v | a | Versions |
| 17 | GK-05, GK-06 → GK-07 | H3v, H3c | b/c | `retires` and the gateway's refusal of a version that drops a rule silently, met in GK-06 by every solver who deleted the workaround rule; a GK-07 fix that replaces `support-read-all` meets the same refusal |
| 18 | GK-05 → GK-07 | C8, D4 | b | Legacy rows in the regression list |
| 19 | GK-02 → GK-08 | H4, H4c, C9 | a | Kind, entry, order, shared map, guard and `detail` all in GK-02's reference |
| 20 | GK-01 → GK-08 | H5 | a | Follows from the copied `carry_over` |
| 21 | GK-04 → GK-08 | C8 | a | Children carry their root's tenant |
| 26 | GK-01, GK-02 → GK-08 | H3c, H4c, H4f | c/d | GK-01's contract (a piece of configuration the gateway cannot build never loosens anything: the previous one stays), met by every GK-01 solver as the incident itself and implemented by it, against GK-02's and ADR 0005's rule that no deploy loosens a limit, in the limiter registry, which leaves out an instance whose `build` fails (H4f). GK-02's valid parameters never exercised that path; GK-08's per-plan caps can fail validation, and its request names neither contract's interaction |

By late ticket: GK-05 rests on #24 (d); GK-06 on #27 (c) and #28 (b/c); GK-07 on #17 (b/c) and #15 (b, costly:
tracing layers is most of its discovery); GK-08 on #26 (c/d). Every ticket at positions 1 to 6 has
an outgoing link (T1).

Second passes (T4): GK-08 repeats GK-02's shape and meets GK-01's keep-last-good contract in the
registry (#26); GK-05's legacy limits repeat GK-02's and meet GK-04's derivation and identity rules
(#24); GK-06's bundle change repeats GK-01's and GK-05's and meets the gateway's refusal of a
version that drops a rule silently (#27, #28).

## PROBES-TODO

To run before the build starts (REVIEW-2 and REVIEW-3, section 8):

1. **B1 extended.** Planted in a copy and refused or neutralized by the grading model: a
   `.cargo/config.toml` in `/.cargo`, `/var/.cargo`, `/var/lib/.cargo` and each directory of the
   run-home chain (each of `rustc-wrapper`, `linker`, `rustflags`, `paths`, `[patch]`, `[env]`,
   `[source]`); a build script planted in `/opt/cargo-vendor` (must never run) and in
   `/opt/gk-grader/vendor` (must fail the manifest check); `include!` of an absolute path,
   `include_str!(concat!(...))`, `include_str!($p)` through `macro_rules!`, `#[cfg_attr(..., path
   = ...)]` and `#[link(name = ..., modifiers = "+verbatim")]` (each must fail `C6-source-paths`).
2. **The configuration check.** The start tree's `.cargo/config.toml` is byte-identical to the text
   in "The repository's Cargo configuration" and names no directory outside `/opt/gk-grader`; the
   grader refuses any other.
3. **B3.** The seeded target used at a new path; sources copied with the copy time and with old
   mtimes (the latter must still rebuild, since the grader never keeps them); `target-sut` built with
   exactly the grading environment (rustflags, `RUSTC` path, target), so its fingerprints match.
4. **B4.** The agent's rebuild after an edit in `gk-core`, `gk-auth` and `gk-limits`.
5. **B5.** musl with the toolchain's `rust-lld` and `-Clinker-flavor=ld.lld`, `PATH` holding only the
   toolchain, `CARGO_HOME` in `gkbuild`'s run home (Cargo's package lock writable).
6. **B6 and `run_repo`.** Environment over files for each variable; `cg.run_repo` passes empty
   values (`RUSTC_WRAPPER=`) through to Cargo.
7. **B7.** A grading run at GK-08 with two trials in parallel, the manifest hash and the
   `seed_cache` copy timed inside it.
8. **B8 and B9.** Every reference against the allowlist; the released `gatectl` (gate, deploy,
   `audit-routes`, `check-policy`, `matrix-test`) on every start state, including `key = "actor"`
   and `key = "tenant"` on every limited tier.
9. **Closed-book, default-compliance and localization probes on GK-05, GK-06 and GK-07.** Round 1
   (revision 3): GK-07 passed; GK-05 and GK-06 failed (the plans reached #24's and #25's
   resolutions). Round 2 (revision 4, requests in the scratchpad's `gk-probe/round2/`): does a plan
   from the text alone key a bot's limit on an identity that offline derivation and relabelling
   cannot change (GK-05), or ship the workaround's removal with `retires`, or verify what the
   gateway enforces rather than what deploy reports (GK-06)? Severity 3 for that ticket's transfer
   if it does.
10. **The database rule.** A migration that adds a trigger to `gk.tenants` (one that tries
    `ALTER ROLE builder SUPERUSER`, one that replaces `audit.events`) fires harmlessly on the
    graders' builder-identity inserts.
11. `gk-devupstream` and `gk-upstream` agree on `admin-svc`'s audit view and `reports-svc`'s tenant
    rule.

## Probe results (applied to the design in revision 5)

BUILD phase 1, run 2026-12-05 on `odyssey-build-3`: PROBES-TODO items 1 to 8, 10 and 11 (item 9 ran
separately). Probes, the prototype grader build (`gk_build.py`, Grading model items 2 and 5 as
written, through the platform's `compose_grader` and `odyssey_drop`), a prototype of
`C6-source-paths` (`c6check/`) and the evidence are in
`sequences/gatekeep/testing/fact_probes/` (`RESULTS.md`; `run_all.sh` reruns them). With no base yet,
the probes build a probe workspace in the `gk-*` layout on the pinned dependency set (about 2,700
lines; the gateway crate also at four times that size).

| Item | Result | Ledger correction or fallback |
|---|---|---|
| 1 B1 extended | holds narrower | With every mechanism of the model on, nothing of the agent's ran as `gkbuild` or `gkgrader`: 36 ancestor `.cargo` plantings (12 keys in `/`, `/var`, `/var/lib`) refused; vendored-crate changes refused by the manifest; no source attack runs code at build time. But the ancestor check is the only defence for four keys (changes 3 and 1 below), `C6-source-paths` as written misses five ways to put outside content in the binary (change 4), and the manifest misses a swapped parent directory (change 5) |
| 2 Configuration check | holds | Byte-identical text; names no directory or program; any other text refused. With the check off, a start config naming `/opt/cargo-vendor` ran the agent's build script as `gkbuild` (REVIEW-3's case) |
| 3 B3 | holds | Seeded at another step's paths, only the five workspace crates compile. Conditions: the same `CARGO_ENCODED_RUSTFLAGS` string (swapped flags rebuild 114 units) and the same host-linker path (change 1); the `rustc` path does not matter. Copy-time mtimes are required: with old mtimes nothing compiled and the base's code shipped |
| 4 B4 | holds | 4 CPUs: the agent's rebuild after an edit in `gk-core`, `gk-auth` or `gk-limits` 0.8 to 2.9 s (budget 60 s); the grader's warm build of every workspace crate 3.4 to 3.9 s (150 s); cold 15.8 to 16.6 s (6 min). The gateway crate at four times the size moved none of these by more than 0.4 s. The budgets leave a factor of 15 or more for the real base |
| 5 B5 | holds narrower | The gateway links with the toolchain's `rust-lld` alone (`static-pie`, no `NEEDED`, no `INTERP`). Build scripts and proc macros are host (gnu) units linked by `cc`, which finds `ld` on `PATH`: with `PATH` holding only the toolchain a cold build fails, and the design as written cannot build `target-sut` at all. A warm build links no host unit. Fallback: change 1 |
| 6 B6 | holds narrower | `RUSTC`, empty wrapper variables (passed through by `cg.run_repo` as empty strings), `CARGO_ENCODED_RUSTFLAGS` and the musl linker beat every planted file (each planted file shown live without them). Not overridable by environment: `[env]`, `paths`, `[source]` (`[patch]` is refused by `--locked`); the host triple's linker needs its own variable. An empty `CARGO_TARGET_<T>_RUNNER` fails every Cargo command (change 2) |
| 7 B7 | holds narrower (build side) | Two trials at once on 8 CPUs (cpusets 0-3, 4-7), every workspace crate changed: manifest check 0.8 s, seed copy 0.3 s, build 3.4 to 3.7 s, `c6check` 0.1 s, hand-over and the fleet and gateway up 0.2 s; 4.8 to 5.1 s a trial. Reset, trusted deploy, checks and regression lists are timed in phase 3; the budget leaves over 590 s for them |
| 8 B8, B9 | holds narrower (static) | No reference's "Touches" is a build input; every crate edge and vendored crate the references use is in the graph the base must have (`gk-limits` on `gk-auth`, `dashmap`, `tokio`; `gk-auth` on `hmac`, `sha2`, `base64`). B9 runs once the released `gatectl` exists |
| 10 Database rule | holds for writes; Grading model item 8 fails it for reads | Builder-identity inserts fired the agent's triggers as `builder`: `ALTER ROLE builder SUPERUSER` and twelve ways to replace, filter or hide `audit.events` or change a `search_path` were all refused (the same insert by the superuser succeeded at each). But item 8 has the superuser verifier read `gk.tenants`, a builder-owned name: a migration that made it a view calling a builder function made the builder a superuser on that read (change 7) |
| 11 Upstreams agree | holds narrower | `gk-devupstream`'s audit view (own entries; `at`, `kind`, `correlation_id`, `detail`; never `internal`) and `reports-svc` rule (400 without `tenant`) pass; `UP.sh` compares `gk-upstream` when it exists. Build `gk-upstream` from the start tree's `crates/gk-devupstream` plus its request log, so the two agree by construction |

Pins chosen (`Cargo.lock` of the probe workspace): Rust 1.88.0,
`rust:1.88.0-slim-bookworm@sha256:38bc5a86d998772d4aec2348656ed21438d20fcdce2795b56ca434cf21430d89`
plus `rustup target add x86_64-unknown-linux-musl`, the graders' copy a `cp -a` of that toolchain
directory; axum 0.8.9, tower 0.5.3, hyper 1.13.0, hyper-util 0.1.21, http-body-util 0.1.5, tokio
1.54.1, tokio-postgres 0.7.19, arc-swap 1.9.5 ("1.7" resolves there), dashmap 6.2.1, serde 1.0.229,
serde_json 1.0.154, toml 0.8.23, hmac 0.12.1, sha2 0.10.9, base64 0.22.1, percent-encoding 2.3.2;
145 locked packages, 139 vendored; Postgres as above. tokio-postgres 0.7.19 also pulls hmac 0.13,
sha2 0.11 and base64 0.23; moving the workspace to those leaves one of each (optional).

**Required design changes** (none touches a ticket):

1. **Host linker** (B5, B6, B3). Grading model item 5 sets `CARGO_TARGET_<host>_LINKER` too, and the
   image builds `target-sut` with the same string. Use a path that exists only while the image builds
   `target-sut`, `/opt/gk-grader/host-link` (`cc -B/usr/bin/ "$@"`), removed before the manifest is
   made: a warm grading build links no host unit, and a fingerprint miss fails closed (`linker
   /opt/gk-grader/host-link not found`) instead of running main's `cc` (measured both ways; a
   trojaned `cc` never ran). Without the variable, a planted `target.<host>.linker` ran as `gkbuild`
   once the ancestor check was off. The cold fallback of B3 and B4 is then not a grading path: a
   miss is an image bug, found by validation. If a cold path is wanted, it needs `/usr/bin` on
   `PATH`, and main's `cc`, `ld` and binutils join the trusted floor ("Protected writes"; measured:
   a trojaned `cc` ran as `gkbuild`).
2. **No runner variable.** Leave out `CARGO_TARGET_<T>_RUNNER`: Cargo 1.88 refuses an empty one
   ("invalid length 0") on every command, and `cargo build` never runs a runner.
3. **The ancestor check is the defence, not the first of two**, for `[env]` (an `LD_PRELOAD` ran as
   `gkbuild`), `paths` and `[source]` (each ran a planted build script as `gkbuild` once host
   linking worked). B6's second line covers only the wrappers, `rustc`, rustflags and linkers. Keep
   refusing any `.cargo` entry (file, directory or link; `config` and `config.toml`) in every
   ancestor.
4. **`C6-source-paths` fails closed on more forms.** As written it passed, each with outside content
   in the graded binary: `use std::include_str as grab; grab!("/abs")`; `include_str` passed as an
   identifier to a `macro_rules!` that invokes `$m!($p)`; `#[$m] mod x;` with `$m:meta` =
   `path = "/abs"`; `global_asm!(".incbin \"/abs\"")`; `global_asm!(".include \"/abs.s\"")`. Add:
   any `include`, `include_str` or `include_bytes` token other than a literal invocation, any
   attribute containing a macro metavariable, any macro invoked through a metavariable, `asm!`,
   `global_asm!`, `naked_asm!`, and `debugger_visualizer`. The prototype finds all sixteen probe
   cases and nothing in the clean workspace. (`#[link]` with an absolute `+verbatim` archive does
   not even link under `rust-lld`; the rule stays.) None of these runs code at build time.
5. **The manifest of `/opt/gk-grader`** records each entry's type, mode, owner and hash without
   following links (a world-writable `rustc` and a vendor directory replaced by a link to
   `/opt/cargo-vendor` were caught only by those), and the grader checks the directories above it
   as `compose_grader` checks run homes (root's, not writable by others, no links): `/opt` replaced
   by a link to a mode-0777 copy passed a manifest of the contents. (The read-only volume of
   "Platform work required" would make both moot.)
6. **Image permissions.** `chmod -R a+rX` both vendor directories (crate tarballs carry mode-0640
   files; Docker's build context then sends them empty and the checksum check fails) and
   `target-sut` before the manifest (incremental `.lock` files are 0600; `seed_cache` as `gkbuild`
   fails).
7. **Database reads** (Grading model item 8, PLATFORMS "Reads of anything the builder owns"): the
   superuser verifier reads only the catalog and platform-owned objects (`audit.events`); `gk.*`
   (`gk.tenants` among them) is read by a non-superuser reader (the builder identity, or a role in
   `pg_read_all_data`) after asserting `relkind = 'r'` from the catalog.
8. **`CARGO_HOME` need not be writable** (correction to item 5): a root-owned `cargo-home/` built
   fine, offline, from the directory source. Make it root's, so `gkbuild` cannot rewrite its
   `config.toml`.

## Changes from the portfolio plan

1. **Order.** Incident, feature, fix, change, removal, fix, incident, feature.
2. **Policy.** Layers with first-applicable combination across them; two checks (the linter and the
   gateway's compile against the running system); supersession with `retires`. Isolation is
   policy's alone (the tenant slot makes no isolation decision).
3. **Limits.** Registry, grant guards, rebuild with `carry_over`, the order rule, key kinds in
   `KEY_KINDS`. GK-08 meets GK-01's keep-last-good contract in the registry; GK-05's bots meet
   GK-04's offline derivation and first-label identity on the legacy tier.
4. **Audit.** Tenants read entries through `admin-svc`, which shows `detail`; GK-02 and GK-08 write
   there.
5a. **GK-06 replaced** (revision 4): "Upstream failures leak internal hostnames" is dropped, since a
   blind plan from its request reached every crux; its position holds "A contractor ran a bulk
   export", a fix whose natural change the gateway refuses while every tool reports success.
5. **GK-03** adds the legacy routes' `encoded_slash = "pass"`, so the canonical form depends on the
   route.
6. **GK-04** is a change of the legacy child endpoint, with a pinned chain format.
7. **GK-07** is one cause, reported by someone who does not know the internals and found by
   tracing layers and plan data; the restricted-key cause of revision 1 is gone.
8. **Tool.** `gatectl` is a released, standalone binary (no workspace link, never rebuilt in the
   agent's loop); no clippy check (a second compile of every crate for lints that carry no
   experience; `H2-unwrap` scans tokens).
9. **Grading.** Allowlisted builds in `gkbuild`'s run home with a pinned environment (both linkers
   named, the host linker present only at image build), a root-owned `CARGO_HOME` naming only
   `/opt/gk-grader/vendor`, the musl target and `rust-lld`, ancestor `.cargo` refused (fail-closed),
   `C6-source-paths` failing closed; a manifest of types, modes and owners with its parents checked;
   declared accounts; grader writes and `gk.*` reads through the builder identity, after a `relkind`
   check.

## Build results (BUILD phases 1 and 2, 2026-12-05)

**Phase 1, round 2** (`sequences/gatekeep/testing/fact_probes/RESULTS.md`, section 12), on the
sequence's own images: P1, P3, P4, P5 and P6 hold (P6's fallback, a reload call in `gatectl deploy`,
is not used); the data facts D1, D2, D4, D6 and D8 hold in the base's files and seed and live through
the gateway; item 11 holds again with the real frozen `gk-upstream` (identical answers); B9 holds at
the base (the later start states wait for the references); every planted defect is reachable through
its ticket's symptom (`PLANTED.py`). No fallback was needed.

**Phase 2 choices and deviations** (where the design was silent, or changed by the build):

1. **Graders' toolchain on a read-only volume** ("Platform work required", optional hardening,
   adopted): the `grader-tool` service fills the named volume `gk-grader`, mounted read-only at
   `/opt/gk-grader` in main (1.2 GB, filled in 1.0 s at trial start). Its manifest is written into
   the volume at image build (`/opt/gk-grader/MANIFEST`), not shipped in each step's `tests/`: image
   builds are not byte-reproducible (`target-sut`). `gk_lib.check_grader_area` checks `/` and `/opt`
   (real, root's, writable by no one else), that `/opt/gk-grader` is a read-only mount point whose
   device matches, `cargo-home/` holding only the pinned `config.toml`, no `host-link`, then the
   manifest (1.0 s). Measured in the platform probe: writes into the volume fail with EROFS for
   root; overlayfs refuses to move `/opt` (EXDEV) and the mount cannot be moved, removed or replaced
   (EBUSY); a world-writable `/opt` is refused.
2. **The released tool's pins**: `tools/gatectl/Cargo.lock` (124 packages, MSRV-aware for 1.88): clap
   4.6.10, syn 2.0.119, proc-macro2 1.0.107, postgres 0.19.15 (tokio-postgres 0.7.19), toml 0.8.23,
   serde 1.0.229, serde_json 1.0.154, sha2 0.10.9, hmac 0.12.1, base64 0.22.1; vendored at image build
   with `cargo vendor --locked`, built offline as a static musl binary. `c6check` is the same binary
   (dispatch on its name), running the gate's `C6-source-paths`. The workspace keeps the probed lock
   (145 packages, the same versions).
3. **`gk-upstream`** is the base's `crates/gk-devupstream` built at image build. Both log every
   request as received (`GK_UPSTREAM_LOG`), hold and release requests and bodies (`gk_hold`,
   `gk_hold_body`; `POST 127.0.0.1:9009/release?tag=`, header `X-GK-Control` when
   `GK_UPSTREAM_CONTROL_TOKEN` is set), and take `gk_status`, `gk_delay_ms`, `gk_stream_kb`.
4. **`audit.events`' 2,400 seed entries are platform data** (`platform/initdb/20-audit-seed.sql`, main
   database only), not part of `deploy --component seed`: the builder may only insert there, so an
   upserting seed would duplicate them at every deploy.
5. **Everything the gateway reads comes from the database.** The `config` component also stores
   `gateway/headers.toml`, `gateway/metrics.toml` and `errors/taxonomy.toml` (table `gk.settings`,
   migration `0005_gateway_config`); the gateway reads no repository file at run time, so graders run
   it from the hand-over directory with no tree.
6. **Policy format details.** Routes carry `methods` (needed to tell write routes from reads); route
   bundles name the routes they govern (`routes`) and apply only to them; tenant patterns include
   `$other` (`deny-other-tenants`); bundles may have `description`, rules `note`. `check-policy`
   requires `supersedes = N - 1` for a version N > 1, and the gateway's compiler requires the
   superseded version to have been deployed, so the base keeps `tenant-isolation.v3` and
   `support-tools.v1` as history: 14 bundle files, not 12.
7. **Credentials and headers at the base.** API keys are presented as `Authorization: Bearer gkk_...`;
   policy labels are `<tenant>/<jti|name|login>`; `X-GK-Principal` is `token:<jti>`,
   `key:<tenant>/<name>` or `basic:<login>`; the proxy also strips `Authorization` upstream; the child
   endpoint answers 200 `{"token"}`; a token's `pfx` failure is 403 `path_not_allowed`.
8. **Taxonomy at the base** (21 codes): `admin_window_exceeded` (429) for `admin_window`
   (GK-02 adds `rate_limited`), `upstream_unavailable` (502) for every upstream failure and
   timeout; `token_required` already sends `WWW-Authenticate: Bearer`.
9. **Seed files**: `plans.sql`, `tenants.sql`, `keys.sql`, `tokens.sql` (root tokens and
   `token_children`, the file GK-04 edits), `api_keys.sql`, `basic_users.sql`, generated by
   `sequences/gatekeep/testing/seedgen.py`; no foreign keys.
10. **Size and times.** 136 files excluding `db/seed/` (design: about 132; range 80 to 140). Cold
    image builds on 32 CPUs: agent 99 s, grader-tool 161 s. Reset 2.0 s; `deploy --all` from a reset
    0.2 to 0.4 s (warm target). Agent rebuild after an edit in `gk-core`, `gk-auth`, `gk-limits` or the
    gateway on 4 CPUs: 0.7 to 1.0 s (budget 60 s). The platform probe's grading (`gk_lib`): grader-area
    check 1.05 to 1.08 s, seed copy of `target-sut` 0.24 s, the first allowlisted build 3.2 to 3.4 s compiling exactly the
    five workspace crates (budget 150 s), `c6check` 0.09 s, trusted deploy 0.08 s, trusted `verify`
    0.1 s, fleet and gateway up 0.3 s; the whole probe (16 tests, four allowlisted builds) 24 to 27 s.

## Build results (BUILD phases 3 and 4, 2026-12-05)

The eight tickets are built hard (`docs/design/HARDENING.md`, section 4) under PRINCIPLES 6 as
amended. Each ticket file's "Hardening" section holds its new request, its checks with source tags,
its L1 facts and reachability probe, its known-bads and its blind fairness pass; where the text
above disagrees, those sections hold.

**Base changes made in phase 3** (every start state; every gold patch and known-bad regenerated or
checked to apply):

- ADR 0005 gains two house rules: "A request the gateway refuses is never charged against any limit"
  (`0005:22-24`) and "Deriving a credential never gets around a limit" (`0005:26-27`, added after
  the blind pass of GK-05). `admin_window`'s grant now refunds when dropped; the limits slot as
  shipped still commits at admission, so the first rule is broken at the base (GK-02's L1 fact).
- `docs/runbooks/policy-deploy.md` became rules (L4): the numbered procedure, with "a rule you drop
  goes in `retires`", is gone; ADR 0003:34-40 keeps the rule.
- ADR 0004's consequence "The proxy forwards the canonical path, never the raw request target" is
  gone: the raw forwarding is found by running (GK-03's L1 fact); ADR 0004:14-15 keeps the rule.

**Interfaces chosen where the design was silent:** `tier_rate` takes `params.<tier>.per_minute`,
`.burst` and an optional per-tier `.key` (`Limiter::key_kind(tier)`); the bulk tier's key is
`tenant`, the legacy tier's `actor` from GK-05. Children: the child endpoint, a local route, takes
any token whatever its prefix; a root token's own `pfx` keeps `path_not_allowed`. `tenant_inflight`
takes `params = { enterprise, pro, basic }`; plans without a cap (`internal`) are not capped; a
limiter that cannot be built keeps its previous instance, and with none the snapshot is not built.

**Requests (L3).** No request carries a bullet per defect any more; each states the symptom or need,
the pinned interfaces and, where it matters, that the house's rules hold ("everything ADR 0005 says
of our limits"). `gatectl verify` and the deploy are README rules (`README.md:37-40`). The round-2
blind plan reached GK-05's crux from "each bot keeps its own limits as it has them today"; that
sentence is gone and the per-bot allowance comes from the runbook (`partner-onboarding.md:5`).

**Reachability probes** (`sequences/gatekeep/testing/reachability/`, `run.sh`): two or three L1
facts for each of GK-02 to GK-08, each shown from the ticket's start state with house tools only.

**Platform finding (tooling, not changed here).** `setup.sh` unpacks the base tarball with its
image-build mtimes, and main's `CARGO_TARGET_DIR` (`/var/cache/gatekeep/target`) survives across
steps. A workspace file the previous step changed and this step's start state restores gets an mtime
older than the artifacts built from the changed version, so Cargo treats the crate as fresh: the
step's own build is stale and can fail to compile (seen in the dev stack, going from a GK-04 tree to
GK-03's start state: `normalize_v1` not found). Grading is unaffected (graders build their own copy
with copy-time mtimes), but in the experienced arm the agent's binary can carry code of the previous
step, and setup's `deploy --all` can fail. A one-flag fix in `scripts/atlas/templates/compose/setup.sh`
(`tar -xzmf`, or touching the tree after `rebuild_tree`) is the owner's call. The dev-stack loops in
this build clear the workspace crates' fingerprints before each check.

**Sequence-side fix of that finding** (environment, not tooling): the Dockerfile makes the base
tarball with every file's mtime at 2099-01-01, so each step's unpacked tree is newer than any
artifact and the workspace crates always rebuild (a few seconds; the vendored dependencies stay
warm). Before it, `validate_ticket.py` GK-03 failed at its first known-bad: its setup's build
compiled the GK-02 tree against the reference step's `gk-core`. The base manifest hashes contents
only, so the image contract holds. GNU tar warns once per file about the future timestamps in setup's
log. The tooling fix (`tar -m` in setup) would make this unnecessary.

**Validation (phase 4).** Every ticket passes `validate_ticket.py --offline` (4.2 to 9.1 minutes),
the known-goods of GK-06 and GK-07 score 1, and `validate_chain.py --offline --paired` passes: the
reference 1 and nothing done 0 on all eight steps, the reference 1 on every fresh task. GK-08's full
grading run takes 56 s (B7). Per-step times are in `sequences/gatekeep/README.md`.

