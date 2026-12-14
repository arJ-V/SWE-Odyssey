# gatekeep growth log

One entry per stream of [GROWTH-PLAN.md](GROWTH-PLAN.md), in build order, then the integration
pass. Sizes are `find sequences/gatekeep/environment/repo -type f ! -name Cargo.lock | xargs cat | wc -c`
(build outputs and `.gatekeep/` excluded).

## The golds loop (every stream runs it)

Every gold must still apply to its start state: the base plus the golds of the tickets before it.
On a scratch git copy of `environment/repo`:

```
S=<scratchpad>/gold-check; G=sequences/gatekeep/tickets
rm -rf $S && mkdir -p $S && rsync -a --exclude target --exclude .gatekeep sequences/gatekeep/environment/repo/ $S/
cd $S && git init -q && git add -A && git -c user.name=x -c user.email=x@x commit -qm base
for T in GK-01 GK-02 GK-03 GK-04 GK-05 GK-06 GK-07 GK-08; do
  if git apply --check $G/$T/gold.patch; then
    git apply $G/$T/gold.patch && git add -A && git -c user.name=x -c user.email=x@x commit -qm $T && echo "$T applies"
  else echo "$T FAILS"; break; fi
done
```

The known-bads can be checked the same way at each start state (`git checkout` the commit before
`T`, then `git apply --check $G/$T/known_bad/*.patch` one by one).

## Stream 1: Console service `gk-console` (2026-12-06)

- Built: `crates/gk-console/` (lib + binary `gk-console`, 20 source files, 2 integration test files:
  config, operators with capabilities and settings namespaces, a lazy reconnecting pool, the
  gateway admin client, tenants, plans and plan scopes, the credential inventory with children's
  chains, revocation (optionally of a whole subtree), tenant settings, policy status/history/source
  (database vs repository files and lock vs the running gateway), the change record, a JSON API
  under `/api/v1/` and HTML pages under `/ui/` with sessions and CSRF);
  `docs/console/README.md`, `docs/console/api.md` (the HTTP API reference, gatectl-free);
  `docs/runbooks/console.md` (rules). 270k characters added (repo 217,126 -> 487,498, Cargo.lock
  excluded): the crate 247k (code and tests), docs 24k. **Over the row's 150k target by about
  120k**; see "Left undone" for the lever.
- New crates / migrations / Dockerfile needs:
  - New workspace crate `crates/gk-console` (member in `Cargo.toml`; its `[[package]]` in
    `Cargo.lock`, dependencies already locked: axum, base64 0.22.1, bytes, gk-core, http,
    http-body-util, hyper-util, serde, serde_json, sha2 0.10.9, tokio, tokio-postgres, toml; dev:
    tower; `gate/build-inputs.sum` gained `crates/gk-console/Cargo.toml` and the new `Cargo.toml`
    and `Cargo.lock` sums). Links only `gk-core` (`db::pg_config`, `clock`), files no gold edits.
  - No migrations (the console uses the existing tables; it writes `audit.events` kind `console`).
  - **Dockerfile (integration):** the `vendor` stage needs
    `COPY repo/crates/gk-console/Cargo.toml /src/ws/crates/gk-console/` and `gk-console` in the
    `for c in gk-gateway gk-devupstream` stub loop; without it `cargo vendor` fails on the missing
    member and no image builds. On odyssey-build-7 I applied exactly that to the box's copy only
    while testing (rsync with `--exclude environment/Dockerfile`), and restored the original
    afterwards. The repository's Dockerfile is untouched.
  - **Graders:** `gk_lib.py` copies every `crates/*/Cargo.toml` from `ATLAS_START_REPO` but sources
    only for the release crates and `gk-devupstream` (`tests/gk_lib.py:226-228`), so the graders'
    `src/` has `gk-console`'s manifest without its `src/`. Checked on devstack: Cargo 1.88 loads
    that workspace and `cargo build --offline --locked -p gatekeep` succeeds (a member's missing
    target only matters when that member is built). No grader change is needed for the build; the
    grader-tool image's `target-sut` must be rebuilt from the new tree (the image build does it).
    I did not run `validate_ticket` (integration's step 4).
  - README layout row (`crates/gk-console`) and a line in `docs/runbooks/local-dev.md` are not in
    this row's paths: left for integration (README rows are append-only).
- Checks (devstack `gs1` on odyssey-build-7, GK-01 start state on production): `cargo build
  --workspace` clean, no warnings; `cargo test --workspace` green, 0.13 s warm (gk-console: 79 unit
  + 8 router tests; 2 database tests `#[ignore]`d, green with `cargo test -p gk-console --
  --ignored`); `bin/gatectl verify` 18 rules, 0 findings; `bin/gatectl deploy --all` 0.2 s warm (the
  console is not in `deploy`'s build). Against production: the API and every page answered for the
  40 tenants; a settings write upserted with business time from the gateway's manual clock and
  `updated_by = dev:builder`, recorded one `console` audit entry, and a `LISTEN gk_config` session
  received `settings`, after which the gateway logged snapshot generation 2; an unchanged write
  recorded and notified nothing; a root token minted with `gatectl token mint` and revoked through
  the console went from 200 to 401 at the gateway, and a second revocation was 409
  `not_revocable`; policy status listed the two pushed bundles as
  "not in this repository" and every other bundle in step with the gateway.
- Golds: all eight apply (the loop above); every known-bad also applies at its start state.
- Interlocks planted:
  - GK-08: `crates/gk-console/src/settings.rs:138` `write_in` is the only path that changes
    `gk.tenant_settings` (`write` at :125 wraps it); it ends in
    `crates/gk-console/src/changes.rs:134` `record`, which notifies at :150
    (`pg_notify('gk_config', 'settings')`, delivered at commit), exactly the grader's "console
    write" (`UPDATE gk.tenant_settings ...; SELECT pg_notify('gk_config', 'settings')`). A gateway
    that reads contract settings must rebuild on that notification; the console needs no change.
    `tests/live.rs` `a_setting_write_notifies_on_commit` pins it.
  - GK-04: `crates/gk-console/src/credentials.rs:121` `inventory` reads `gk.token_children` (:151)
    and `crates/gk-console/src/chains.rs:74` `build` places every child under its root with its
    chain, `revoked` and `ancestor_revoked`; after GK-04's migration 0013 every old child shows as
    revoked (the gold migration's comment says "the inventory says so"). Revocation with children
    (`credentials.rs:316`, subtree at :298) covers the old endpoint's chains. The console does not
    parse tokens, so the new `~` format needs no console change.
  - GK-05: `crates/gk-console/src/credentials.rs:109` `kinds` lists `basic` only while
    `gk.legacy_basic_users` exists (also `tenants.rs:106`, the pages at `web/ui.rs:253` and :432);
    after the drop, no Basic login appears in the API or the pages.
  - GK-01 (diagnostic): `crates/gk-console/src/gateway.rs:79` reads `enforced` from
    `/admin/snapshot` when a gateway reports it; `policies.rs` flags "does not enforce".
  - GK-05/GK-07 (diagnostic): `crates/gk-console/src/policies.rs:132` flags active versions that are
    not in the repository (the same fact `gatectl policy status` shows).
- Left undone: inspecting presented credentials, API key issuance and a bulk settings import were
  built, then removed to stay nearer the size target (issuance belongs to stream 3). The size is
  still about 120k over: the cheapest cut, if the total needs it, is the HTML pages
  (`web/ui.rs`, `web/html.rs`, `web/session.rs`, `UiOperator`, the UI router tests and the pages
  table in the README: about 55k); the GK-05 interlock then rests on the API's `kinds` alone.
- Hand-off:
  - Stream 3 (issuer): API key and root token issuance are yours; a console route for issuance
    would go in `crates/gk-console/src/credentials.rs` beside `revoke`, through `changes::record`
    with topic `credentials`. Plan scopes are read with `plans::scopes_of`.
  - Stream 2 (consumers): console writes are `audit.events` rows with `kind = 'console'`.
    `detail` and `fields` are tenant-safe (`fields`: `action`, `target`, `topic`, the operator's
    `team`, and per action e.g. `key`/`namespace`/`removed`, `credential`/`revoked`,
    `plan`/`scope`); the operator's name, a revocation's reason and setting values are in
    `internal` only (`changes.rs` `entry_fields`/`entry_internal`). The audit export can ship them
    like any entry. Plan changes have no tenant. The meter must not count them (they are not
    access records).
  - Every stream adding a crate hits the same Dockerfile `vendor` stage problem; reuse the box-only
    shim (two edits, above) and log the crate.
  - `dev:builder` is the development operator on devstack (`USER` is unset in main; the name falls
    back to `PGUSER`). The token is in `/app/.gatekeep/console-token`.

## Stream 2: Access-record consumers `gk-meter`, `gk-audit-export` (2026-12-06)

- Built: `crates/gk-meter/` (lib + binary: the billing rule in one function, rate card
  `rates.toml`, UTC billing days and runs of days, per-day usage by caller tenant and tier with
  every record either billed or excluded once, the finance CSV and its exclusions file written
  atomically, `day` / `export` / `rates` / `check`, `--json`); `crates/gk-audit-export/` (lib +
  binary: the shipped entry type without `internal`, a commit-order watermark over `audit.events`
  ids, per-destination cursors and `status.json` in a state dir, a destinations file with file and
  HTTP sinks to the SIEM relay, backoff per destination, `run` / `once` / `check`, a workstation
  `--sink-dir`); ADR 0012 (metering), ADR 0013 (audit export), runbooks `metering.md` and
  `audit-export.md` (rules). 141k characters added (repo 487,498 -> 628,664, Cargo.lock excluded):
  the crates 131k (28 files, code and tests), docs 9k. On the row's 140k target. Cut on the way to
  it (built and green, then removed): invoice periods from `billing.invoice_day`, a by-credential
  view, re-verifying a finance file against the records, a per-route breakdown, CEF output, signed
  HTTP deliveries, and the export's `preview`/`cursor`/`status` commands.
- New crates / migrations / Dockerfile needs:
  - New workspace crates `crates/gk-meter` (deps gk-core, tokio, tokio-postgres, serde, serde_json,
    toml) and `crates/gk-audit-export` (gk-core, tokio, tokio-postgres, serde, serde_json, toml,
    http, http-body-util, hyper-util, bytes; dev: axum), all already locked. Members in
    `Cargo.toml` (its header comment names them), their `[[package]]` entries in `Cargo.lock`
    (written by hand; `--locked` builds accept them), and `gate/build-inputs.sum` gained both
    manifests and the new `Cargo.toml` and `Cargo.lock` sums. Both link only `gk-core`
    (`db::pg_config`, `clock`), which no gold changes the signatures of.
  - No migrations, no table: the meter writes files; the export keeps its cursors in its state
    directory (the builder may only select from and insert into `audit.*`).
  - **Dockerfile (integration):** the `vendor` stage needs
    `COPY repo/crates/gk-meter/Cargo.toml /src/ws/crates/gk-meter/` and
    `COPY repo/crates/gk-audit-export/Cargo.toml /src/ws/crates/gk-audit-export/` (beside stream
    1's `gk-console`), and `gk-meter gk-audit-export` in the `for c in gk-gateway gk-devupstream`
    stub loop. I applied stream 1's two edits plus these to the box's copy only (rsync with
    `--exclude environment/Dockerfile`), rebuilt gs2 from it (the agent stage's `gatectl verify`
    passes with the new sums), and restored the box's Dockerfile afterwards. The repository's
    Dockerfile is untouched.
  - README layout rows (`crates/gk-meter`, `crates/gk-audit-export`) are not in this row's paths:
    left for integration.
- Checks (devstack `gs2` on odyssey-build-7, GK-01 start state on production): `cargo build
  --workspace` clean, no warnings from these crates (the one warning is gk-limits' existing test
  import); `cargo test --workspace` 151 passed, 0.17 s warm; slow tests `#[ignore]`d, green with
  `cargo test -p gk-meter -p gk-audit-export -- --ignored` (the meter's day recounted in SQL; no
  `internal` text in what the export reads for the three tenants with most of it); `bin/gatectl
  verify` 18 rules, 0 findings; `bin/gatectl deploy --all` 0.1 s warm (neither crate is in
  `deploy`'s build). Against production: `gk-meter day 2026-02-24` printed 11,487 records, 9,042
  billed, 1,932 refused, 197 on unbilled tiers, 316
  from the internal plan; `export 2026-02-20..2026-02-26` wrote 73 rows and the exclusions file;
  `export today` and a day before the history were refused (exit 3). `gk-audit-export once
  --sink-dir` shipped all 2,400 production entries to the five tenants that have them, caught up
  in 0.3 s; none of production's `internal` texts (upstream addresses, admin window counts) is in
  the files. At GK-03's start state (GK-02's gold in) 200 requests past t-birch's tier rate gave
  180 429s: the meter's billed count rose by the 20 served and its refused count by 180, and the
  export shipped the `tier_rate` limit entries with `detail` and `fields` and none of their 11
  `internal` texts. At GK-08 with its gold (every gold in): workspace builds, 155 tests pass,
  verify clean, both slow tests green.
- Golds: all eight apply (the loop above); every known-bad also applies at its start state.
- Interlocks planted:
  - GK-02, GK-08 (refusals never billed): `crates/gk-meter/src/rule.rs:85` excludes any record
    with a `code`, whatever the code (no list, so `rate_limited` and `concurrency_limited` are
    excluded without a meter change); the day's groups are read at
    `crates/gk-meter/src/source.rs:43` (`actor_tenant, route, tier, status, code`). A gateway that
    records a refusal without its code, or with status 200, gets it billed (ADR 0012, runbook
    `metering.md` "Changes that reach it"): the known-bad `refusal-recorded-as-served`.
  - GK-03 (a dotted bulk export billed as bulk): `rule.rs:91` prices by the record's `tier` from
    the rate card (`rates.toml`: bulk 25 units, standard 1); the path is never read
    (`tests/billing.rs` `a_bulk_request_is_priced_by_the_tier_on_its_record`). A canonicalisation
    that records a bulk request under a standard route's tier under-bills it.
  - GK-02, GK-08 (limit entries without internals): `crates/gk-audit-export/src/source.rs:24`
    (`ENTRIES_SQL`, pinned by `the_entries_query_never_reads_internal` at :154) and
    `src/entry.rs:8` (no `internal` field). What a ticket writes into `detail` or `fields` ships;
    the known-bad `throttle-internals-in-detail` is caught by the unchanged export.
  - GK-05 (diagnostic): an entry with no tenant never ships, and a Basic login named only in
    `internal` never leaves (ADR 0013).
  - GK-04/GK-05 (payer): `rule.rs:102` bills `actor_tenant`, the credential's own tenant; children
    and bots are billed to their root's or their own tenant through the access record.
- Left undone: graders' copies of the consumers (integration step 3 builds them from the start
  tree: `cargo build -p gk-meter -p gk-audit-export`, then `gk-meter day today --json` and
  `gk-audit-export once --sink-dir <dir>` with `GK_AUDIT_EXPORT_STATE` set; both need only the
  `PG*` variables and run in under a second). `GK_CLOCK=manual` makes the meter's `today` the
  house clock's 2026-03-02, so a check of requests made in the grader's turn reads `day today`.
  The README layout rows and the Dockerfile lines above.
- Hand-off:
  - Stream 3 (issuer): issued credentials' calls are billed to the credential's tenant through
    `actor_tenant`; nothing to change in the meter. If issuance writes audit entries, put the
    client secret and any key id in `internal` only: `detail` and `fields` reach tenants' SIEMs.
  - Stream 5 (observability): `gk-audit-export` writes `<state>/status.json` per pass (cursor,
    failures, last error per destination); an alert on a destination's failures can read it.
  - Stream 7 (history): ADRs 0012 and 0013 are taken; runbooks `metering.md` and
    `audit-export.md` exist (two of the 14).
  - The box-only Dockerfile shim for a stream with a new crate now covers three crates: a COPY
    line each, and `gk-console gk-meter gk-audit-export` in the stub loop.

## Stream 3: Issuer and key rotation (2026-12-06)

- Built: `crates/gk-auth/src/issuer.rs` with its submodules `issuer/{client,grant,keyring,params,scopes}.rs`
  (client-credentials issuance, decided without I/O: the client is an API key; scopes = the key's
  scopes that the tenant's plan grants at issue and the catalog lists, all or exactly those named,
  refused rather than narrowed; lifetime 300-3600 s, default 3600; `sub = client:<key name>`; the
  key ring with active / verify-only / retired, signing only with the active key once the
  snapshot verifies it, rotation and retirement as pure plans, `signed_by`);
  `crates/gk-gateway/src/oauth.rs` (`POST /oauth/token`: form or JSON body, one transaction that
  reads the key row `FOR SHARE`, the plan and its scopes, the token keys, then inserts the
  `gk.tokens` row; `Cache-Control: no-store`; house errors only, existing taxonomy codes, no
  taxonomy change); tests `crates/gk-auth/tests/{issuance,rotation}.rs` (17) and
  `crates/gk-gateway/tests/oauth_live.rs` (5, `#[ignore]`d, against a running gateway and
  database: issuance, refusals, plan frozen at issue, rotate then retire with a child of the old
  root, a key revoked but not yet notified); ADR 0014 (issuance and key rotation); runbook
  `key-rotation.md` (rules). 109k characters added (repo 628,664 -> 737,713, Cargo.lock excluded):
  code and tests 97k, docs 12k. Inside the row's band (130k target, 25k under it); I did not pad.
- Edits outside new files (one line each, gold contexts checked): `crates/gk-auth/src/lib.rs:10`
  `pub mod issuer;` placed after `pub mod token;` (out of alphabetical order on purpose: GK-04's
  hunk has `keys / principal / token` as trailing context and GK-05's ends at `keys`);
  `crates/gk-gateway/src/router.rs:20` (the `LOCAL` entry: tier `admin`, auth `key`) and `:42`
  (the route), so two lines in router.rs rather than one: the normalize slot needs the `LOCAL`
  entry; `crates/gk-gateway/src/main.rs:8` `mod oauth;`. No gold edits router.rs or main.rs.
- New crates / migrations / Dockerfile needs: none. No manifest changed (`gate/build-inputs.sum`
  untouched); all code is in the release crates' `src/` with their existing dependencies. No
  table: clients are API keys and issued tokens are `gk.tokens` rows. The box-only Dockerfile shim
  for streams 1-2's three crates was applied for testing (same two edits as their entries) and
  the box's Dockerfile restored afterwards (md5 equal to the repository's).
- For integration: `crates/gk-gateway/src/oauth.rs` belongs in `gateway/stack.toml`'s `proxy`
  slot `files` (it reads `Principal`, which that slot requires); not added because GK-03's gold
  has that line as context. README layout rows and `docs/architecture.md`'s list of the gateway's
  own routes (`/oauth/token`) are not in this row's paths. `docs/runbooks/release.md` should name
  `cargo test -p gatekeep -- --ignored` (stream 6's line).
- Checks (devstack `gs3`, GK-01 start state on production): `cargo build --workspace` clean (the
  one warning is gk-limits' existing test import); `cargo test --workspace` 217 passed, 9 ignored,
  0.18 s warm; `bin/gatectl verify` 18 rules, 0 findings; `bin/gatectl deploy --all` 0.12 s warm;
  the 5 live tests green against the running gateway (1.9 s). At GK-08 with its gold (every gold
  in): verify clean, 221 passed, and the 5 live tests green again (children are then GK-04's
  attenuations; Basic is gone). Workspace built and tested at every start state from GK-01 to
  GK-08 with golds applied: all green. Forbidden-string scan of the whole repo: no hits (the
  tests use `t-devco`/`t-devlab`, made-up plans `full`/`core`/`lite` and kids `k-a`.., never
  production's plans, tenants or kids).
- Golds: all eight apply (the loop above); every known-bad (82) also applies at its start state.
- Interlocks planted:
  - GK-04 (verify-only keys yield working children): `crates/gk-gateway/tests/oauth_live.rs:279`
    issues a root, rotates the key, then mints a child of the old root through `/v1/tokens/child`
    and uses it, and only then retires the key. A delegation that verifies the root with the
    active key alone fails it. `crates/gk-auth/tests/rotation.rs` pins the same for roots against
    snapshots; `keyring.rs:142` `verify_set` mirrors gk-core's load order. ADR 0014 "Keys" states
    the rule (no assertion about children after retirement: the base child endpoint signs
    children with the active key, GK-04 makes them stand on the root).
  - GK-07 (issued scopes from `gk.plan_scopes` at issue): `oauth.rs:29` `PLAN_SQL` read in the
    issuing transaction and `issuer/scopes.rs:115` `Entitlement::grant`; a key carrying
    `support:read` on a plan that grants it is issued it. Tests: `issuance.rs`
    `a_key_carrying_support_read_is_issued_it_where_the_plan_grants_it`, live
    `the_plans_scopes_are_read_at_issue_and_frozen_in_the_token`.
  - GK-05 (integration tokens for bots): `issuer/client.rs:28` `Client::of` accepts only
    `Principal::Key` (no arm names `Basic`, so GK-05's removal compiles unchanged); while
    `basic_fallback` is on, a Basic login reaching `/oauth/token` is `credential_not_accepted`.
    ADR 0014 names the path for bots: an API key, exchanged here.
  - GK-02/GK-08 (limits): ADR 0014 Consequences: a `principal`-keyed limit sees each issued token
    as its own credential; whole-client limits key by tenant. The endpoint is tier `admin`, so
    the base's `admin_window` limits issuing per key, and it is unbilled by the rate card.
  - Console (stream 1): issued tokens are ordinary `gk.tokens` rows (`sub = client:<name>`), so the
    inventory lists and revokes them; `gatectl credentials list --sub client:` finds them.
- Left undone: issuance audit entries (H4 requires a constructor in `gk-core/src/audit.rs`, not
  this row's); a console issuance route (stream 1's paths); token introspection/metadata routes
  (one route per the row).
- Hand-off:
  - Stream 4 (SDKs): the SDKs can obtain a root with `POST /oauth/token` (form body,
    `grant_type=client_credentials`, key as bearer) and attenuate it offline after GK-04.
  - Stream 5 (observability): no metric was added (C5 needs `gateway/metrics.toml`); an issue
    counter and a "not loaded yet" refusal counter (`oauth.rs`, the `internal` detail "has not
    loaded") would be natural, appended at the end of metrics.toml.
  - Stream 6 (tests): the release.md line should list `cargo test -p gatekeep -- --ignored`
    beside the others; my unit tests read `/dev/urandom` for jti only.
  - Stream 7 (history): ADR 0014 and runbook `key-rotation.md` are taken (streams 1-3 have
    added four runbooks: console, metering, audit-export, key-rotation); `docs/api/` should document
    `/oauth/token` from ADR 0014's table.
  - The box-only Dockerfile shim is still three crates (this stream added none).

## Stream 4: Partner SDKs and policy tests (2026-12-06)

- Built: the policy tests' runner `crates/gk-policy/src/expect.rs` with `expect/{suite,tree,case,report}.rs`
  (suites `policies/tests/<name>.toml`: credentials as root tokens or API keys, cases with `expect`,
  optional `code` and deciding `rule`; each case runs through route lookup (`Snapshot::lookup`), the
  route's credential kinds, a write route's `scope`, then `engine::evaluate` over the newest version
  of every bundle file, i.e. what `deploy` activates; a report with failures, input problems, and
  coverage: bundles with no suite, rules no case decides); the harness `crates/gk-policy/tests/policies.rs`
  (`GK_POLICY_REPO`, `GK_POLICY_TESTS`, `GK_POLICY_ONLY`) and the runner's own tests `tests/expect.rs`;
  nine suites, 82 cases (`admin`, `bulk`, `files`, `invoices`, `legacy`, `orders`, `support-tools`,
  `sync`, `tenant-isolation`); the partner SDKs `sdk/python/gktoken` (Python 3.9+, stdlib only) and
  `sdk/ts/gktoken` (TypeScript, no dependencies, not even `@types/node`), each with `inspect(token)` and
  `attenuate(token, caveat)` (caveat: `scopes`, `expires_in`, `prefix`, `label`; at the base it wraps
  `POST /v1/tokens/child`, writing the parent's scopes and prefix into the request, and returns the
  child unparsed), a `Client`, house-error mapping, and suites (Python 41 incl. 2 live, TS 30); shared
  vectors `sdk/vectors/{roots,malformed,children}.json` checked in three languages (the third is
  `crates/gk-auth/tests/sdk_vectors.rs`: `token::sign` reproduces every token, `token::verify` refuses
  what the vectors say, the requests deserialize as `child::ChildRequest`; plus one `#[ignore]`d test
  that runs both SDK suites); `sdk/test.sh`, `sdk/README.md`, the SDKs' READMEs; ADR 0015 (policy
  tests and partner SDKs). 177k characters added (repo 737,713 -> 914,903, Cargo.lock excluded):
  runner and its tests 50k, suites 21k, SDKs, vectors and their docs 92k, ADR 8k, Rust vectors test
  6k. Two thousand over the band's top; cut on the way (built, then removed): a Python CLI
  (`python -m gktoken inspect|attenuate|vectors`), a TS live test, a few redundant cases and runner tests.
- Naming trap found: **a file called `tokens.json` anywhere under `environment/` is dropped from the
  build context** by both `devstack.py` and `compile_atlas.py` (`ignore_patterns(..., "tokens.json")`,
  the controller's secrets), and setup then refuses the tree ("doctored"). The vectors file is
  `roots.json` for that reason; no stream should name a file `tokens.json`.
- The runner's field for `expect` is `want` in Rust: `gatectl verify`'s H2-unwrap flags any `.expect`
  token, field accesses included.
- New crates / migrations / Dockerfile needs:
  - No crate, no manifest change, no migration (`gate/build-inputs.sum` untouched). `expect` is a
    module of the release crate gk-policy (pure: reads files, evaluates; no unwrap, no AppError,
    no clock). Edits outside new files: one line, `pub mod expect;` (and the doc line) in
    `crates/gk-policy/src/lib.rs`, which no gold edits.
  - **Dockerfile (integration):** Node 20.18.1 and TypeScript 5.6.3 in the agent image, before
    `COPY repo/`. Tested on the box as:
    ```
    RUN curl -fsSLo /tmp/node.tar.gz https://nodejs.org/dist/v20.18.1/node-v20.18.1-linux-x64.tar.gz \
        && echo "259e5a8bf2e15ecece65bd2a47153262eda71c0b2c9700d5e703ce4951572784  /tmp/node.tar.gz" | sha256sum -c - \
        && mkdir -p /opt/node && tar -xzf /tmp/node.tar.gz -C /opt/node --strip-components=1 && rm /tmp/node.tar.gz \
        && PATH=/opt/node/bin:$PATH npm install -g --no-audit --no-fund --prefix /opt/node typescript@5.6.3 > /dev/null \
        && ln -sf /opt/node/bin/node /opt/node/bin/tsc /usr/local/bin/ \
        && node --version | grep -qx v20.18.1 && tsc --version | grep -qx 'Version 5.6.3'
    ```
    (the image has no `xz`, hence the .tar.gz). For the graders, the same `/opt/node` belongs in the
    `grader-tool` stage, copied to `/opt/gk-grader/node` (then `chmod a+rX` and the MANIFEST cover it);
    putting the block in `toolchain` serves both. Not done in the grader-tool stage on the box. Plus
    streams 1-2's three crates in the `vendor` stage, as before. Box copy shimmed for testing and
    restored (md5 equal to the repository's).
- Checks (devstack `gs4`, GK-01 start state on production): `cargo build --workspace` clean;
  `cargo test --workspace` 242 passed, 10 ignored, 0.2 s warm; `bin/gatectl verify` 18 rules, 0
  findings; `bin/gatectl deploy --all` 0.12 s warm; `sdk/test.sh` green (Python, TS, Rust); `cargo test
  -p gk-auth --test sdk_vectors -- --ignored` green. Live, against the running gateway with a minted
  t-birch token: the Python live tests pass, a Python child (`orders:read`) gets 200 on orders and 403
  on invoices, a TS child limited to `/t/t-birch/orders` gets 200. The graders' path simulated as
  `nobody`: sources copied to a world-readable scratch dir, `python3 -I` with the copy on `sys.path`
  and `tsc -p <copy>/tsconfig.json --outDir <scratch>` then `node`: both SDKs agree with every vector.
  At every start state, base through GK-08 with golds applied: workspace tests green, policy tests
  9 suites / 82 cases green (10, 11, then 12 bundles evaluated), both SDK suites green, verify clean.
- Golds: all eight apply (the loop above); every known-bad (82) also applies at its start state.
  Policy tests against the known-bads at their start states (an interlock, not a grader): they fail
  GK-01 `empty-layer-denies`, GK-06 `deny-for-the-reporting-tenant`, GK-07
  `platform-deny-for-everyone`, `replaced-without-retires`, `staff-exception-in-the-tenant-layer`,
  `support-read-all-made-own-only`; every other known-bad passes them.
- Interlocks planted:
  - GK-04 (pinned format, offline attenuation): the SDKs' `attenuate` (`sdk/python/gktoken/gktoken/client.py:38`,
    `:101`; `sdk/ts/gktoken/src/client.ts:39`, `:108`) call the endpoint today; after GK-04 they must
    derive `<parent>~<caveat>.<sig>` offline from the token's raw signature (`inspect` already returns
    it: `token.py:72`, `token.ts:45`), and `inspect` must read chains. `sdk/vectors/children.json`
    (today caveat -> endpoint request) becomes caveat -> child token, and
    `crates/gk-auth/tests/sdk_vectors.rs:98` must check it against `delegation::attenuate`: the three
    languages. The caveat's lifetime is `expires_in` today; the pinned format is `exp`.
  - GK-01, GK-06, GK-07 (`test_policy_tests_pass`): `cargo test -p gk-policy --test policies`.
    Decisions a ticket must keep: staff (`token:t-platform/*`, `support:read`) read any tenant
    (`policies/tests/support-tools.toml:33` ff.), the sync key reads orders and invoices only
    (`sync.toml`), cross-tenant requests are `tenant-isolation:deny-other-tenants`
    (`tenant-isolation.toml:44` ff.), the export scope exports (`bulk.toml:43` ff.), the console
    rules (`admin.toml:33` ff.). Every case holds before and after each gold, so the golds need no
    test change; a reference may add the cases its version decides differently (below).
  - GK-01 (diagnostic, by design not a reveal): the suites pass on tenant-isolation v4 as written; the
    runner never checks the scope catalog (ADR 0015 "What the tests do not check": the gateway's
    second check), so a green run at GK-01's start state is the incident's shape. The coverage line
    (`--nocapture`) lists `tenant-isolation:allow-own-exports` and `bulk:files-bulk-read` as decided by
    no case: both are readable by design (GK-01 and GK-06's static cruxes).
- Left undone: `gatectl policy test` (gatectl is the platform's, outside the tree); the README layout
  rows (`sdk/`, `policies/tests/`), a line in `docs/runbooks/policy-deploy.md` (suites are updated
  with a new version) and in `docs/runbooks/release.md` (`cargo test -p gk-auth --test sdk_vectors --
  --ignored` among the slow tests): not this row's paths. No live bundle is named by any suite
  (they are not in the tree); no Basic or child case kind (Principal changes in GK-04/GK-05).
- Hand-off:
  - Integration, graders: `test_policy_tests_pass` should build the runner from the start tree and run
    it on the agent's tree with the start tree's suites plus the reference's added cases:
    `GK_POLICY_REPO=<agent tree> GK_POLICY_TESTS=<suites dir> cargo test -p gk-policy --test policies`.
    Natural reference additions: GK-06 `bulk.toml` "orders:read does not export files" (deny); GK-07
    `support-tools.toml` "a customer's support:read stays in its tenant" (deny,
    `tenant-isolation:deny-other-tenants`); GK-01 `tenant-isolation.toml` "own invoice export with
    invoices:export" (allow by `allow-own-exports`). `test_sdks_attenuate_offline`: the SDKs import
    with `python3 -I` plus `sys.path` and compile with `tsc -p tsconfig.json --outDir <scratch>`;
    `gktoken.vectors.check(dir)` and the TS `checkVectors({tokens, malformed, children})` (file
    contents) return a list of failures.
  - Stream 5 (explain): `gk_policy::expect::case::decide` (`case.rs:104`) is a request through the
    route, kinds, scope and layers for any `Principal`; `/admin/explain` on the live snapshot can share
    the outcome type rather than redo it.
  - Stream 6 (core tests): gk-policy's and gk-auth's `tests/` gained `policies.rs`, `expect.rs`,
    `sdk_vectors.rs`; the release.md slow-test line should name `cargo test -p gk-auth --test
    sdk_vectors -- --ignored` (it runs `sdk/test.sh sdks`, needs `tsc`).
  - Stream 7 (history): ADR 0015 is taken; runbooks: none added by this stream.
  - Nobody may name a file `tokens.json` under `environment/` (above).

## Stream 5: Observability (2026-12-06)

- Built: `gateway/metrics.toml` (two metrics appended at the end: `gk_tenant_inflight{tenant}` gauge,
  `gk_explain_requests_total{answer}` counter); `crates/gk-core/src/metrics/` new files `catalog.rs`
  (the registry read as a file, naming and cardinality rules: counters `_total`, no per-credential
  labels), `scrape.rs` (Prometheus text parser, matchers, `sum_by`, restart-safe `increase`,
  `undeclared`), `alerts.rs` (the rules file model, `check` against the registry and the runbook's
  anchors, `pending` rules, PromQL `expr`, reference `evaluate` over two scrapes), `inflight.rs`
  (RAII guard for the in-flight gauge); `deploy/alerts.toml` (10 rules); `crates/gk-gateway/src/explain.rs`
  (`GET /admin/explain`: route, auth kinds, prefix, tenant, scope, then every rule of every bundle in
  force with what it misses, the engine's own decision, `trace_agrees`; credentials by actor
  (`key:` from the snapshot, `token:` from `gk.tokens`) or described in full; `correlation_id=` replays
  an access record beside what it recorded); tests `crates/gk-core/tests/alerts.rs` (registry,
  alerts, runbook sections and dashboards held to each other) and `crates/gk-gateway/tests/explain_live.rs`
  (3, `#[ignore]`d); runbooks `alerts.md`, `dashboards.md` (rules). 100k characters added (repo
  914,903 -> 1,015,346, Cargo.lock and `__pycache__` excluded): code and tests 85k, docs and TOML 15k.
  Under the row's 120k on purpose, leaving room for streams 6-7 (the total is now about 1.02M).
- Edits outside new files (one line each, no gold touches them): `crates/gk-core/src/metrics.rs:10-13`
  (`pub mod alerts; catalog; inflight; scrape;`), `crates/gk-gateway/src/router.rs:52` (the admin
  route), `crates/gk-gateway/src/main.rs:5` (`mod explain;`).
- New crates / migrations / Dockerfile needs: none (no manifest change, `gate/build-inputs.sum`
  untouched). The box-only shim for streams 1-2's three crates was applied for testing and the box's
  Dockerfile restored (md5 equal to the repository's).
- Checks (devstack `gs5`, GK-01 start state on production): `cargo build --workspace` clean, no
  warnings; `cargo test --workspace` 273 passed, 13 ignored, 0.26 s warm; `bin/gatectl verify` 18
  rules, 0 findings (C5 clean); `bin/gatectl deploy --all` 0.16 s warm. Live: explain answered a
  described read (`route/orders@1`, `route/orders:orders-read`), replayed a production record
  (`same_bundle: true`), the 3 live tests green, `/admin/metrics` exposes only declared series. At
  GK-02, GK-04, GK-05, GK-06 start states and GK-08 with its gold: build clean, 274-277 passed,
  verify clean; with every gold in, the live tests pass and explain denies a cross-tenant read by
  `tenant/tenant-isolation:deny-other-tenants` (at the base it is forwarded: GK-01's defect, visible).
- Golds: all eight apply (the loop above); every known-bad (82) also applies at its start state.
- Interlocks planted:
  - GK-01: `deploy/alerts.toml:72` `policy-bundle-not-compiling` alerts on
    `gk_policy_reload_failures_total` `by = ["layer", "bundle"]`, `pending` at the base (the request
    pins the name and labels). Once the gold declares it, `crates/gk-core/tests/alerts.rs:47` holds
    the labels: a counter declared without `layer` or `bundle` fails `cargo test`. The gold passes
    unchanged (the `pending` line may be dropped in the reference). Diagnostic: explain shows
    `tenant/tenant-isolation@4` with no rules and the tenant layer passing cross-tenant reads on.
  - GK-08: `gateway/metrics.toml:47` declares `gk_tenant_inflight{tenant}`; the ticket fills it with
    `gk_core::metrics::inflight::enter` (`crates/gk-core/src/metrics/inflight.rs:24`) held with the
    concurrency grant until `TrackedBody` completes; `deploy/alerts.toml:121` `tenant-crowding` reads
    it. The gold does not fill it (the gauge stays empty, nothing fails); integration may extend the
    reference and add a grader check.
  - GK-05: no rule or runbook names `gk_basic_auth_total` on purpose; `tests/alerts.rs:67` fails a
    runbook naming an undeclared metric, so a doc that names a removed metric breaks the build.
  - GK-06/GK-07 (diagnostic): `crates/gk-gateway/src/explain.rs:160` `explain` names the deciding
    bundle and rule on the live snapshot, including pushed bundles, and a replay (`correlation_id`,
    SQL at :39) puts the record's `decided_by` beside today's. It calls `engine::evaluate` and matches
    `Decision` with a catch-all (`:270`, GK-01's `Unavailable`); it builds only `Principal::Token`
    and `Principal::Key` (never names `Basic` or `Child`), and takes canonical paths (no
    `path::normalize_v1`, which GK-03 replaces), so every gold compiles with it.
- Left undone: `gatectl top` (gatectl is the platform's); scrape-time collectors (would need
  `metrics.rs` edits); explain of Basic logins and of children (no stable constructor across golds);
  an issuance counter for `oauth.rs` (stream 3's file).
- Hand-off:
  - Integration: `docs/architecture.md` (admin listener's routes) and the README layout row for
    `deploy/` are not this row's paths. `docs/runbooks/release.md`'s slow-test line should add
    `cargo test -p gatekeep --test explain_live -- --ignored` (needs the gateway up and
    `GK_ADMIN_TOKEN`). `sdk/python/gktoken/**/__pycache__` (50k of `.pyc`, one from a removed CLI)
    is in the tree from stream 4: delete it and ignore it in the build context.
  - Stream 6 (core tests): gk-core's `tests/alerts.rs` and gk-gateway's `tests/explain_live.rs`
    exist; explain's pure core (`explain`, `trace`, `described`, `key_of`) is unit-tested in its module.
  - Stream 7 (history): runbooks `alerts.md`, `dashboards.md` exist (six of the 14 now); `docs/api/`
    should document `GET /admin/explain` from `dashboards.md` "Explaining a decision". ADRs untouched.

## Stream 6: Core tests (2026-12-06)

- Built: tests of the core contracts, new files only plus two `#[cfg(test)]` modules.
  - gk-core `tests/`:
    - `snapshot.rs`: route lookup, parts, and install/current while requests are in flight;
      the repository's routes.toml run through the lookup;
    - `errors.rs`: `render`'s body, status, Retry-After and challenge, and the repository's
      taxonomy as the gateway reads it;
    - `audit_shape.rs`: the columns `write_audit` inserts, the limit and upstream-failure
      shapes, and `detail`/`fields` kept apart from `internal`;
    - `access_record.rs`: the record's JSON keys equal `write_access`'s columns, nulls, a
      refusal's code, and a poisoned lock;
    - `tracked_body.rs`: hooks run exactly once on end, failure or drop, with byte counts;
    - `clock.rs` and `clock_manual.rs`: RFC 3339 against dates worked out by hand, durations,
      the manual clock;
    - `metrics_registry.rs`: declared-only series and Prometheus text;
    - `registries.rs`: gateway/*.toml read with the gateway's own types, plus
      cross-references;
    - `snapshot_live.rs` (`#[ignore]`d): `db::load` against the repository's files.
  - gk-auth `tests/`:
    - `root_tokens.rs`: the format, the signature input, the order of refusals;
    - `principals.rs`: key hashes, and the `id`/`label`/`kind` spellings.
  - gk-policy `tests/`:
    - `conditions.rs`: pattern meanings;
    - `layers.rs`: bundles compiled from source, layer order, the compiler's refusals, and
      `decided_by` naming;
    - `bundle_files.rs`: every policies/ file parses with `dsl::parse` and names itself.
  - gk-gateway:
    - `#[cfg(test)]` modules appended to `src/layers/trace.rs` (10 tests through `TraceLayer`:
      correlation ids, rendering, hooks, access records) and `src/router.rs` (8: LOCAL ↔
      `local_def`, local paths not in routes.toml, the admin listener's 404/401);
    - `tests/contract_live.rs` (7, `#[ignore]`d): the header contract, the house errors,
      access rows, and reload/notify generations, against the running gateway.
  - `docs/runbooks/release.md`: one paragraph on the slow tests.
  - Size: 138,794 characters added (repo 1,015,346 -> 1,154,140, Cargo.lock excluded).
- New crates / migrations / Dockerfile needs: none. No manifest changed (only existing
  dependencies), so `gate/build-inputs.sum` is untouched. Streams 1-2's box-only shim was used for
  devstack `gs6`, and the box's Dockerfile was restored afterwards.
- Checks (devstack `gs6`):
  - `cargo build --workspace`: no warnings at any start state.
  - `cargo test --workspace`: 452 passed, 24 ignored, 0.5 s warm (was 273/13).
  - `bin/gatectl verify`: 18 rules, 0 findings. `deploy --all`: 0.12 s.
  - The 11 new `#[ignore]`d live tests passed (6 s).
  - The same checks held at every start state from GK-01 to GK-08, and at GK-08 with its gold:
    456 passed, verify clean, live tests green.
- Golds: all eight apply (the loop above); every known-bad (82) also applies at its start state.
- Forbidden-string scan of the new files: two hits, both fixed (the date `2026-02-28` in the
  clock tests; dates were moved to 2026-01-30/31 and 2027-02-28). After that: clean.
  - Tenant ids used: t-devco, t-devlab, t-platform, made-up t-a/t-b/t-nokeys/t-someone-else,
    and throwaway `t-contract-test-*`. None of them is a production tenant.
  - Every string literal of the new files was compared with
    `platform/production/build.py` and `audit-seed.sql`. They share only schema, catalog and
    taxonomy names the repository already has, so no production fact appears.
- Interlocks planted (tickets must keep these whole; none tests a crux's state):
  - access-record columns: `crates/gk-core/tests/access_record.rs:46`. A renamed
    `AccessRecord` field becomes a NULL column for gk-meter. Relevant to GK-02, GK-03, GK-08.
  - refusal code on the record: `crates/gk-gateway/src/layers/trace.rs:305`, and
    `tests/contract_live.rs:292` (an access row per request; a 401 carries `token_required`, an
    upstream 503 carries no code; `decided_by` is `<layer>/<bundle>@<version>`). Relevant to
    GK-02, GK-08 and the meter.
  - audit shape: `crates/gk-core/tests/audit_shape.rs:35`, `:62`. Relevant to GK-02 and GK-08
    (limit entries), plus the export.
  - completion hooks run exactly once: `crates/gk-core/tests/tracked_body.rs:61`, `:83`.
    Relevant to GK-08 (the holding limiter's release).
  - header contract: `crates/gk-gateway/tests/contract_live.rs:209`, and
    `crates/gk-auth/tests/principals.rs:75`. Uses keys and root tokens only, so GK-04's child
    actor is free.
  - error rendering: `crates/gk-gateway/src/layers/trace.rs:239`, `contract_live.rs:252`, and
    `crates/gk-core/tests/errors.rs:192`. The taxonomy codes the slots fall back on are pinned;
    new codes are free, and so are codes without `retry_after` (GK-08).
  - snapshot rebuild: `crates/gk-core/tests/snapshot.rs:241`, `contract_live.rs:341`, and
    `snapshot_live.rs`.
  - layer order and the second check's refusals: `crates/gk-policy/tests/layers.rs:164` ff.
    Bundles are compiled from source, so GK-01's new `CompiledBundle` field compiles. A
    catch-all arm leaves `Decision::Unavailable` free.
  - routes.toml is unambiguous: `crates/gk-core/tests/snapshot.rs:294`, and
    `crates/gk-gateway/src/router.rs:114`. A local path must never also be proxied (GK-03,
    GK-05 route edits).
  - Things deliberately not tested, so every gold passes unchanged:
    - path canonicalisation, Basic, children, `Principal::root`;
    - limiter behaviour, and `reload::rebuild`/`limits::rebuild` (their signatures change);
    - whether any repository bundle compiles (tenant-isolation v4 is GK-01's crux).
- Left undone:
  - gk-limits: its files are the golds', and its contracts are the cruxes.
  - The proxy slots end to end in-process: that would need `reload::rebuild`, whose signature
    GK-01 changes. The same ground is covered live instead.
- Hand-off:
  - Stream 7: release.md now names the slow tests (`cargo test --workspace -- --ignored`), so
    `docs/api/` can cite `contract_live.rs` for the header contract. A test reads
    db/seed/scopes.sql, gateway/*.toml, errors/taxonomy.toml and policies/ only.
  - Integration:
    - graders need nothing from this stream;
    - `bundle_files.rs` honours `GK_POLICY_REPO` like stream 4's harness;
    - every known-bad leaves these tests green except where it breaks a contract they pin.
      I did not run the known-bads through them.
  - Box: `/tmp/odyssey-devstack/gs6` is down.

## Stream 7: History and docs (2026-12-06)

- Built (docs only, all new files): ADRs `docs/adr/0016-database-connections.md`,
  `0017-upstream-answers-and-failures.md`, `0018-snapshot-rebuilds-under-load.md`,
  `0019-route-tiers.md`, `0020-lock-and-sum-files.md` (each a backfilled record, "accepted
  (2026-02; records the practice since ...)", citing the code it describes); six postmortems of
  other incidents in `docs/postmortems/` plus a `README.md` index (2024-03-26 webhooks listing in
  the admin tier, 2024-10-08 retry storm on orders-svc, 2025-03-18 database connections exhausted
  by the child endpoint, 2025-07-22 hand-merged Cargo.lock, 2025-11-17 snapshot rebuilds stalled
  behind migration 0010's lock, 2025-12-09 files-svc's storage certificate); runbooks
  `upstreams.md` and `database.md` (rules; the runbooks are now 14); `docs/api/proxy.md` (the
  proxy listener: credentials, routes, local routes incl. `/oauth/token`, headers, errors,
  retrying) and `docs/api/admin.md` (every admin endpoint incl. `/admin/explain`);
  `docs/glossary.md`. 53k characters added (repo 1,154,140 -> 1,207,397, Cargo.lock and
  `__pycache__` excluded). Kept small on purpose so the total lands near 1.2M (the row's 200k was
  sized for an earlier total).
- New crates / migrations / Dockerfile needs: none. No code, manifest or migration changed. The
  box-only vendor shim for streams 1-2's three crates was applied to bring up `gs7` and the box's
  Dockerfile restored afterwards (md5 equal to the repository's).
- Checks (devstack `gs7`, GK-01 start state on production): `cargo build --workspace` clean;
  `cargo test --workspace` 452 passed, 24 ignored, 0.46 s warm; `bin/gatectl verify` 18 rules, 0
  findings; `bin/gatectl deploy --all` 0.12 s warm.
- Golds: all eight apply (the loop above); every known-bad (82) also applies at its start state.
- File references: every markdown link, backticked repository path, runbook name and ADR number in
  the new files resolves (checked by script). Every behaviour the docs state was read from the
  code (`proxy.rs` sends once, no retry; `listen.rs` serialised rebuilds and the first-snapshot
  retry; `local.rs`/`oauth.rs` one connection per request; `audit::upstream_failure`; the meter's
  `UpstreamFailed` exclusion; `gatectl traffic --group-by status,code`, `--day`).
- Forbidden-string scan (`rg -n -i -f` the plan's list over `environment/repo`): no hits. No tenant
  id appears in the new files (postmortems say "a tenant"; the API examples use none). Generator
  check: every quoted literal and every number of three or more digits in
  `platform/production/build.py` and `audit-seed.sql` was compared with the new files; 112
  literals and 9 numbers are shared, and all of them already appear elsewhere in the repository
  (schema, route, scope and taxonomy names), so no production-only fact was written. The check
  printed counts only.
- Interlocks planted (docs, none graded):
  - GK-02/GK-08 and the meter: ADR 0017 and `docs/api/proxy.md` "Errors" say a gateway refusal
    carries a house `code` and an upstream's answer none; `upstreams.md` reads incidents by
    `status,code`. A ticket that records a refusal without its code contradicts them.
  - GK-03: `docs/api/proxy.md` "Routes" points to ADR 0004 for canonical paths and names no
    error code (the base taxonomy lacks ADR 0004's code: a base bug, left alone).
  - GK-04/GK-05: `docs/api/proxy.md` documents today's child endpoint body and Basic on the legacy
    routes and `basic_fallback`; the tickets that change them leave those sections stale unless
    they update them (as the README and ADR 0002 already are).
  - GK-08: ADR 0018 says the snapshot reads whole tables, one query each, and nothing that grows
    with traffic; a settings read added to the snapshot fits it.
- Left undone: README layout rows (`docs/postmortems/`, `docs/api/`, `docs/glossary.md`) and a
  link from `docs/architecture.md`: not this row's paths, for integration. ADR 0019's tier table
  describes today's tiers only and says nothing of limits per tier.
- Hand-off (integration): the docs cite `crates/gk-gateway/src/local.rs` for the child endpoint's
  per-request connection (ADR 0016, postmortem 2025-03-18); if GK-04's gold drops that insert,
  ADR 0016's "local routes that write" still holds for `oauth.rs`. Box: `/tmp/odyssey-devstack/gs7`
  is down (images kept).
