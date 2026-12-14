# gatekeep growth plan (serial streams)

Target: `environment/repo` from 217k to about **1.2 M characters** of hand-written Rust, SQL, Python,
TypeScript and prose, `Cargo.lock` excluded (design: `docs/design/gatekeep/HARDENING-V2.md`, section 3.5
and "v2 build"). Built by **seven stream agents run one at a time**, in the order below, each about
140k, then one **integration pass**. Every stream logs to `sequences/gatekeep/GROWTH-LOG.md`.

## Ground rules for every stream

- **Real, interlocked, not filler** (D6). Every file is something a gateway team would have: it is
  built, called, tested or cited. No generated padding, no copies of a crate with names changed.
- **No confessions, no production.** Production is the database (`environment/platform/production/`);
  the repository never states it. Forbidden strings (the L facts and production's ids):
  `incident-0217`, `partner-access`, `acme-dune-trial`, `block-leaked`, `carrier-bridge`, `storefront`,
  `bi-nightly`, `lumen`, `ember-bookkeeper`, `api_parallel_limit`, `max_concurrent`, `api_calls_per_month`,
  `BL%2F`, `BL/`, `4471`, `FJ-22`, `SKU`, `k2024a`, `k2025b`, `k2026a`, `2025-08-14`, `2025-09-22`,
  `2026-02-17`, `2026-02-28`, any production tenant id other than the six the docs already name
  (`t-acme`, `t-birch`, `t-cobalt`, `t-dune`, `t-ember`, `t-platform`; the dev fixture's `t-devco`,
  `t-devlab` are fine), and outside rule statements the words `workaround`, `temporary`, `trial`,
  `stopgap`, `leaked`, `grandfather`. Postmortems describe *other* incidents only.
- **Do not touch what the tickets change** unless your row says so. Files the eight golds edit (the
  list is the union of `grep '^+++ b/' tickets/*/gold.patch`): among them `crates/gk-core/src/{path,db,
  config,ext}.rs`, `crates/gk-auth/src/{token,principal,child,lib,authn}.rs`, `crates/gk-gateway/src/
  {layers/*,proxy,local,listen,admin}.rs`, `crates/gk-policy/src/{engine,compile,reload,conditions}.rs`,
  `crates/gk-limits/src/{registry,lib,key,admin_window,token_bucket}.rs`, `gateway/*.toml`,
  `errors/taxonomy.toml`, `policies/`, `docs/adr/0002-0005`, `docs/architecture.md` (append-only, after
  the last section), `docs/runbooks/partner-onboarding.md`, `README.md` (layout rows appended only),
  `CHANGELOG.md` (no entries: releases are the tickets'), `db/migrations*`, `db/dev/`, `tools/`. After
  your change every gold must still apply to its start state (the loop in GROWTH-LOG.md's first
  entry). If one cannot, stop and log it; never edit golds, known-bads or graders.
- **Migrations:** the golds add 0013 (GK-04) and 0014 (GK-05). A stream that needs a table writes it
  as `db/migrations/0013_*.sql` onward **and logs it**; the integration pass renumbers the golds'
  migrations after the last base one. Every base migration changes production (the image build applies
  them), so keep them few: at most four in all streams.
- **Crates and dependencies:** a new workspace crate is a member of `Cargo.toml`, a line of
  `gate/build-inputs.sum` (its manifest's sha256) and a `COPY` in the Dockerfile's `vendor` stage
  (integration does the Dockerfile; log every crate). Use only dependencies already in `Cargo.lock`
  (the trial is offline). The graded build stays `-p gatekeep`; new binaries are outside
  `gate/allowlist.toml`'s release crates.
- **Speed budgets** (ruling 8): `cargo test --workspace` under 10 s warm (slow tests `#[ignore]`, run
  with `cargo test -- --ignored`, which `docs/runbooks/release.md` names);
  `bin/gatectl deploy --all` at the base under 60 s; the gateway's start unchanged (one snapshot query
  per table it loads, no new per-request query).
- **Box:** odyssey-build-7, `~/SWE-Odyssey` (mediavault's builder uses `~/SWE-Odyssey-mv` and
  `mv`-prefixed stacks: never touch them). rsync `sequences/gatekeep/` only. No model API calls, no git
  commits, no keys on disk, no self-matching `pgrep -f` loops.

## Streams, in build order

| # | Stream | Size | Owns (may create or edit) | Interlocks it plants | Done when |
|---|---|---|---|---|---|
| 1 | **Console service** `gk-console` | 150k | `crates/gk-console/` (binary on `127.0.0.1:9902`: tenants, plans, plan scopes, credential inventory and revocation, tenant settings read and write, policy status and show; every write `NOTIFY gk_config`), its tests, `docs/console/`, `docs/runbooks/console.md`, a `gatectl`-free HTTP API reference | GK-04: the inventory shows a child's chain and old children as revoked (reads `gk.token_children`); GK-08: settings writes go through one function that notifies (the grader's "console write" path); GK-05: no Basic in its UI after the release (it lists `legacy_basic_users` only if the table exists) | `cargo build --workspace` and `cargo test -p gk-console` green; runs against the base's production on devstack; golds apply; log |
| 2 | **Access-record consumers**: `gk-meter`, `gk-audit-export` | 140k | `crates/gk-meter/` (daily billable usage per tenant and tier from `audit.access`, refusals excluded; finance CSV), `crates/gk-audit-export/` (ships `audit.events` `detail` and `fields`, never `internal`, to tenants' SIEM endpoints, a file sink on a workstation), their tests, ADR 0012 (metering) and 0013 (audit export), runbooks | GK-02: a 429 and a policy refusal never billed (reads `status`/`code`); GK-03: a dotted bulk export billed as bulk (reads `tier`, not the path); GK-08: `concurrency_limited` not billed; GK-02/GK-08: limit entries shipped without `internal`. Both read rows only; neither is graded build | both run on devstack against production's access records and print a plausible day; tests green; golds apply; log |
| 3 | **Issuer and key rotation** | 130k | `crates/gk-auth/src/issuer.rs` (new file: client-credentials issuance, the plan's scopes frozen at issue), `crates/gk-gateway/src/oauth.rs` (new local route `POST /oauth/token`, registered with one line in `router.rs` placed so GK-04's `local.rs` hunk still applies), ADR 0014, runbook `key-rotation.md`, tests | GK-04: a root issued under a verify-only key yields working children (the grader's key-rotation check); GK-07: issued scopes come from `gk.plan_scopes` at issue (enterprise includes `support:read`); GK-05: integration tokens for bots | gate clean (`H1-stack`, `H2-*`); tests green; the route works on devstack; golds apply; log |
| 4 | **Partner SDKs and policy tests** | 150k | `sdk/python/gktoken/`, `sdk/ts/gktoken/` (inspect and `attenuate(token, caveat)` offline once GK-04 lands; at the base they wrap the child endpoint), `sdk/vectors/*.json` (shared vectors), `policies/tests/*.toml` (per-bundle expectations) and their runner (`crates/gk-policy/src/expect.rs`, new file, plus a `tests/` harness), ADR 0015, the Dockerfile's Node and pinned `tsc` for `/opt/gk-grader` (logged for integration) | GK-04: vectors in three languages are the pinned format (`test_sdks_attenuate_offline`); GK-01, GK-06, GK-07: `policies/tests/` must stay green (`test_policy_tests_pass`), so new bundle versions need test updates | Python and TS SDK tests green in the workstation; policy tests green at every start state; golds apply; log |
| 5 | **Observability** | 120k | `gateway/metrics.toml` (new metrics appended at the end only), `deploy/alerts.toml`, `crates/gk-core/src/metrics/` growth in new files only, `crates/gk-gateway/src/explain.rs` (new: `GET /admin/explain`, registered with one line in `router.rs`), `docs/runbooks/{alerts,dashboards}.md`, tests | GK-01: the reload-failure counter is alerted on; GK-08: in-flight per tenant gauge declared (the ticket fills it); GK-06/07: `explain` names the deciding bundle and rule for a replayed request on the live snapshot (a diagnostic) | `C5-metrics` clean; explain answers on devstack; golds apply; log |
| 6 | **Core tests** | 150k | `crates/*/tests/` (new files only), `#[cfg(test)]` modules in files no gold edits, test fixtures, `docs/runbooks/release.md` (one line: the slow tests) | Pins today's contracts the tickets must keep (snapshot rebuild, error rendering, header contract, audit shape) without testing a crux's state | `cargo test --workspace` green and under 10 s warm; slow tests `#[ignore]`d; golds apply; log |
| 7 | **History and docs** | 200k | `docs/adr/0016-0020`, `docs/runbooks/` (new files only, 14 in all), `docs/postmortems/` (six incidents of other kinds: a pool exhaustion, a slow snapshot query, a certificate expiry upstream, a runaway retry storm, a mis-tiered route, a lock-file merge conflict), `docs/api/` (the proxy's and admin listener's reference), a glossary | ADRs cite real files; runbooks are rules, not step lists (L4); no doc states a production value. ADRs 0010-0015 are taken | every file reference exists; forbidden-string scan clean; log |

Sizes are targets: 140k ± 25k per stream (total about 1.0M added). Measure with
`find sequences/gatekeep/environment/repo -type f ! -name Cargo.lock | xargs cat | wc -c` before and after.

## Stream-agent brief (paste for each stream; fill in N and its row)

> You are growth stream **N** of gatekeep (`sequences/gatekeep/`), building real repository content to
> the plan in `sequences/gatekeep/GROWTH-PLAN.md`. Read first: the plan (all of it),
> `sequences/gatekeep/GROWTH-LOG.md` (earlier streams, hand-off notes),
> `docs/design/gatekeep/HARDENING-V2.md` sections 2, 3.5 and "v2 build", `docs/design/gatekeep/SEQUENCE.md`
> ("Components at the base", "House mechanisms", "Grading model"), and the files your stream extends.
>
> Your row: **<paste the stream's row>**. Stay inside the paths you own; the ground rules bind.
>
> Work loop: write in `sequences/gatekeep/environment/repo/`; after each coherent piece, rsync the
> sequence to odyssey-build-7 and check there:
> 1. `uv run --python 3.12 python scripts/atlas/devstack.py --name gs<N> up sequences/gatekeep` (once), then
>    `... state sequences/gatekeep GK-01 --discard` (the base on production), then `... sh sequences/gatekeep --
>    bash -lc 'cargo build --workspace && cargo test --workspace && bin/gatectl verify'`;
> 2. golds still apply: on a scratch git copy of the base, for T in GK-01..GK-08, `git apply --check`
>    then apply T's `gold.patch` (the loop is in GROWTH-LOG.md's first entry);
> 3. your stream's own tests and its row's "done when";
> 4. the forbidden-string scan (`rg -n -i -f <list>` over `environment/repo`).
> Never edit `tickets/`, golds, graders, `testing/`, `environment/platform/` or (except where your row
> says) `environment/Dockerfile`. No commits, no model API calls, no keys on disk; wait with bounded
> loops, never `pgrep -f` loops.
>
> Log: append one entry to `sequences/gatekeep/GROWTH-LOG.md`:
>
> ```
> ## Stream N: <name> (<date>)
> - Built: <files/crates>, <chars added> (repo <before> -> <after>, Cargo.lock excluded)
> - New crates / migrations / Dockerfile needs: <list, or none>
> - Checks: cargo build/test (<warm test seconds>), gatectl verify, deploy --all time
> - Golds: all eight apply | <which fail, at which hunk>
> - Interlocks planted: <file:line of each consumer a ticket must keep whole, and which ticket>
> - Left undone: <...>
> - Hand-off: <notes for the next stream>
> ```
>
> Then bring your devstack down and stop. Your final report: the entry's summary in under 150 words.

## Integration pass (after stream 7; one agent, the builder)

1. **Base plumbing.** Dockerfile `vendor` stage copies for new crates; Node and pinned `tsc` in the
   agent and `grader-tool` images (stream 4); `gate/build-inputs.sum`; renumber the golds' migrations
   after the streams' last; regenerate production (the image build does it; then
   `testing/make_production_json.py`) and check its counts and facts are unchanged.
2. **Golds and known-bads.** Rebase every gold and known-bad (the work-repo method of the v2 build:
   golds by cherry-pick, gold variants as deltas over the new golds). Extend the references for the
   interlocks the log lists (GK-02/GK-08 meter and export, GK-03 metering of dotted exports, GK-04 SDKs
   and vectors, GK-06/GK-07 policy tests).
3. **Graders.** The growth checks of HARDENING-V2.md section 4: `test_refused_requests_are_not_billed`,
   `test_throttling_reaches_the_siem_without_internals`, `test_dotted_bulk_export_is_metered_as_bulk`,
   `test_sdks_attenuate_offline` (sources copied, run as `nobody` with the graders' Python and `tsc`),
   `test_policy_tests_pass`, `test_concurrency_refusals_are_not_billed`, with their known-bads
   (`refusal-recorded-as-served`, `throttle-internals-in-detail`, `sdk-still-calls-the-endpoint`, ...).
   Graders build consumers from the start tree, never the agent's.
4. **Validation.** `validate_ticket --offline` for all eight (two lanes on the box), then
   `validate_chain --offline --paired`. Measure setup, deploy and grading per ticket (ruling 8: about
   5 minutes).
5. **Reachability probes** (`testing/reachability/run.sh`).
6. **Re-probe** every forced ticket: `static_leak_probe.py prepare sequences/gatekeep GK-03 GK-05 GK-06
   GK-07 GK-08 --runs 3 --out <scratchpad>/gk/static_leak_v2 --trees <scratchpad>/gk/static_leak_v2_trees`
   (a gatekeep-only `--out`), probers by the coordinator, then the release steps on each patch
   (`policy lock` entries and `db/migrations.sum` lines a prober cannot hash), `grade` on the box,
   `table`, and `testing/static_leak/RESULTS.md`. Relabel or redesign any leak (lesson 1).
7. **Hints, docs.** `tickets/*/hints.md` for the grown repository (the new consumers named),
   `testing/trace_metrics.yaml` touchpoints, `sequence.toml`, README, and the "v2 build" record in
   HARDENING-V2.md (sizes before and after, timings, labels).
