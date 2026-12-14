# relaybox growth: build order (HARDENING-V2.md section 3.5, full size)

One builder, in this order. Before growth the base was 391k characters in 141 files (excluding
`gen/` and lock files); the target is about 1.4M characters in about 480 files. The pre-growth
repository is kept as `docs/design/relaybox/v3-pre-growth-repo.tar.gz` (chain tag h-RB-00).

## 0. Reserved touchpoints (landed; `go test ./...` and `relayctl verify` green, 19 rules)

| Touchpoint | Reservation |
|---|---|
| Go modules | No new modules: the growth uses the standard library and the existing deps (pgx, grpc, protobuf, nats, yaml, uuid). |
| Protos | `Console`: ListTenants, GetTenant, CreateKey, ListKeys, SetKeyScopes, RevokeKey. `Admin`: Create/Get/List/CancelReplayJob. `Events.Import`. New services `Meter` (`meter.proto`) and `AuditExport` (`audit_export.proto`). `gen/`, `api/gen.sum`, `api/proto.lock` regenerated; `rpc_registry.yaml` holds every entry. |
| Outbox kinds | key.created, key.updated, replay_job.created, replay_job.updated, import.started, audit_sink.created, audit_sink.deleted, usage.exported |
| API servers | `internal/api/server.go` registers Meter and AuditExport (`meter.go`, `auditexport.go`). Handlers embed Unimplemented* until built. |
| relayctl | `register(name, command)`; each subsystem adds `cmd/relayctl/<subsystem>.go` with its own init. |
| Metrics | `pkg/metrics` (Prometheus text), `metrics.ServeFromEnv` in every long-running process (no-op without RELAY_METRICS_ADDR). |
| Gate | H1-console-write (`plans` and `tenant_quotas` only from internal/console, no `sql` ops step), H3-vectors runs the Python and TS SDK suites when present. The portal's send-test is already under H3-send-path (internal/). |
| Image | Node 22.12.0 binary (pinned digest) in the toolchain stage; Python 3.11 from Debian. |

Migration numbers (contiguous at the end; the chain's migrations follow the last growth one):

| Range | Owner |
|---|---|
| 0001-0010 | the squashed baseline (existing core) |
| 0011-0013 | console: key details and usage, tenant status, console notes |
| 0014-0016 | portal: portal tokens, test sends, message-log index |
| 0017-0019 | meter: usage days, exports, cursor |
| 0020-0021 | audit export: sinks, batches |
| 0022-0023 | replay jobs: jobs, items |
| 0024 | imports |
| (golds) | the eight tickets' migrations, renumbered after the last growth migration |

ADRs: 0011 console (extended: tenants, keys), 0012 metering, 0013 audit export, 0016 replay jobs,
0017 imports, 0018 metrics and alerts, 0019 customer portal. (Section 3.5 lists 0001-0016 with the
portal folded into 0011; the portal gets its own record because it is a separate surface with its own
redaction rules.)

## 1. Build order

| # | Subsystem | Paths | Target |
|---|---|---|---|
| 1 | Console: tenants, keys, `relayctl tenants|keys` | internal/console, internal/api/console*.go, cmd/relayctl/console*.go | 140k |
| 2 | Import API and pacing | internal/importer, internal/api/import.go, cmd/relayctl/import.go | 40k |
| 3 | Replay jobs | internal/replayjobs, internal/api/replay.go, cmd/relayctl/replay.go, runner in relay-ops | 60k |
| 4 | Meter | internal/metering, cmd/relay-meter, internal/api/meter.go, cmd/relayctl/usage.go | 70k |
| 5 | Audit export | internal/auditexport, cmd/relay-audit-export, internal/api/auditexport.go | 50k |
| 6 | Portal (HTTP/JSON) | internal/portal, cmd/relay-portal | 170k |
| 7 | SDKs | sdk/python/relaysig, sdk/ts/relaysig (shared vectors) | 90k |
| 8 | Observability | pkg/metrics, internal/metrics (DB-side collector), deploy/alerts.yaml, `relayctl top` | 70k |
| 9 | History and docs | ADRs, 12 runbooks, 6 postmortems of other incidents, API reference, architecture | 250k |
| 10 | Core tests | *_test.go for core packages: green at the base and at every gold | 230k incl. subsystem tests |

Rules for every subsystem:
- real code and tests, `go test ./...` and the gate green;
- D6 realism;
- no confessions, and no description of planted or production state;
- postmortems only about other incidents.

A growth subsystem consumes the core contracts (outbox, versioned config, dispatch_log, the replay
rule, sealing, signing). It never names a production-only value.

## 2. After growth

1. Production world: data for the growth tables (usage history, sinks, replay and import history,
   keys, many realistic unrelated notes: ruling 6). Generated in an image build stage, not
   committed (ruling 2).
2. Rebase the eight golds onto the grown base. Each ticket's gold must keep its consumers whole
   (section 4 per ticket: portal, meter, audit export, SDKs, replay jobs). The golds' migrations
   are renumbered after the growth's. Then about 70 known-bads.
3. Graders: the v2 checks section 4 adds (RB-02 portal, audit and SDK checks; RB-04 metered and
   audited; RB-05 v2; RB-06 meter and bulk replay; RB-07 portal and bulk replay). Then refresh
   `frozen.sha256`.
4. `validate_ticket` x8, `validate_chain --offline --paired`.
5. Static-leak re-probe of RB-03, RB-05 and RB-08 (prepare, hand back "probe needed", grade).
6. Reachability probes. Then `hints.md` per ticket version, `trace_metrics.yaml`, `sequence.toml`
   and the design docs.

## Progress

- [x] 0 touchpoints
- [x] 1 console: tenants, keys, contacts, history, scope catalogue, key usage (migrations 0011, 0012)
- [x] 2 import API and pacing (0013)
- [x] 3 replay jobs, relay-jobs (0014)
- [x] 4 meter, relay-meter (0015)
- [x] 5 audit export, relay-audit-export (0016)
- [x] 6 portal, relay-portal (0017)
- [x] 7 SDKs: Python and TypeScript, shared vectors (gate H3-vectors runs both)
- [x] 8 observability: pkg/metrics, internal/metrics, relay-exporter, relayctl top, deploy/alerts.yaml
- [x] 9 docs: ADRs 0012/0013/0016-0019 (+0010, 0011), 16 runbooks, 6 postmortems, docs/api (generated + portal), architecture, READMEs
- [x] 10 tests: subsystem tests + core (sealbox, apierr, delivery, api helpers, natsx, breaker cooldown, store, worker cache, protolint, relayctl); housekeeping (0018)
- [x] extra: API integration tests (bufconn), guides (docs/guides), operations docs, CHANGELOG, tools/vectorgen,
  tools/loadgen, SDK examples, SDK testing helpers, Go SDK middleware, portal catalogue, meter recount, alerts test
- size at the end of growth: 1.111M chars, 347 files (from 391k / 141; target 1.4M / 480: stopped at ~79% to
  leave room for the post-growth steps; more growth possible later: per-ticket consumers add some)

### Build loop (box 2)

`scratchpad/growsync.sh` pushes environment/repo and platform/gate to /tmp/grow on the box, runs
gen, proto-lint --update, migrate sum, gofmt, build, vet, `go test ./...` with a throwaway Postgres
(RELAY_TEST_DATABASE_URL), and the gate, in image `relaybox-toolchain:grow` (toolchain stage with Node),
then copies generated files back. `scratchpad/gtest1.sh ./internal/x` runs one package's tests.

### Notes for the post-growth steps

- frozen.sha256 must be refreshed from the rebuilt image (relay-gate changed; relaysig-verify changed with
  the Go SDK's new files).
- build.py: honour `-- relay:no-transaction` (0017, 0018 use CREATE INDEX CONCURRENTLY); key-ops scopes
  gain keys:admin, usage:read, audit:write, events:import, portal:access; growth tables need production rows
  (usage history, sinks + the audit_export lease held legitimately, replay/import history, contacts, many
  unrelated quota/policy/key notes for ruling 6); production generated in an image build stage (ruling 2).
- singletons.sql now seeds replay_jobs, meter, audit_export rows (RB-05 v2 device: audit_export lease).
- RB-03 expedite-bound p2p test and RB-08 restaged test (pilot fixes) stay.

## Post-growth continuation (in order)

A. Production world (environment/platform/production/build.py + Dockerfile): DONE 2026-12-06. prodgen stage
   builds (18 s); production-db restores (40 tenants, 59,916 events, 1,238 usage_days, 4 sinks, sweep and
   change_relay pinned to dispatcher-b); facts.json byte-identical across no-cache rebuilds; dump
   reproducible (\restrict lines stripped: psql 16.4 rejects them); production.json regenerated.
   1. generate in an image build stage (ruling 2): a `production` stage runs build.py against a scratch
      Postgres inside the stage and writes the dump the db service's initdb restores; drop the committed
      30-production.pgdump.gz (keep facts.json/production.json generation for graders);
   2. apply migrations honouring `-- relay:no-transaction` (0017, 0018);
   3. key-ops scopes += keys:admin, usage:read, audit:write, audit:read, events:import, portal:access;
   4. growth rows: usage_days history (closed days, exports acknowledged), audit sinks for a few tenants
      (+ audit_sink_state), replay job history, imports (incl. t-cobalt's import on 2026-03-01), contacts,
      many realistic unrelated quota/policy/key notes (ruling 6);
   5. RB-05 v2: singletons rows sweep/change_relay held by dispatcher-b until 'infinity'; audit_export held
      legitimately (grader starts relay-audit-export x2 for RB-05's audit check).
B. DONE 2026-12-06 (tags i-RB-00..08 in scratchpad/rebase/old, branch chainI; scripts replay_i.sh,
   regen_i.sh, fix_at.sh, rebase_base.sh). Gold migrations 0019-0024; ops 0020-0026 (RB-04 0021-0023,
   RB-05 0024 release of unexpirable leases, RB-07 0025, RB-08 0026). Consumer updates: RB-02 portal
   viewer lists custom header names (redacted) + bulk replay carries headers; RB-04 drain op (54 queued
   events get event.ingested outbox rows before LEGACY goes), key scopes through the console, bridge
   scope retired; RB-06 worker skips narrowed in-flight deliveries, skipped probe resolves through
   breaker.ProbeSkipped, meter ignores skipped, bulk replay passes over unwanted types, portal filter
   knows skipped; RB-07 worker signs with current secrets (not the fan-out version), every sender call
   site multi-secret (bulk replay, portal test send, meter, audit export). Base: pycache removed,
   .gitignore, gate runs Python with -B, metrics import grouping.
B. Golds: rebase the h-chain (scratchpad/rebase/old, tags h-RB-0*) onto the grown base (new tag i-RB-00..08);
   renumber gold migrations 0011-0016 -> 0019-0024; add per-ticket consumer updates (HARDENING-V2 section 4:
   RB-02 portal viewer redacts custom header values + audit payload names only + SDK vectors for signed
   headers; RB-04 billing events metered/audited; RB-05 v2 singleton release ops step; RB-06 SKIPPED in portal
   log, meter ignores, bulk replay skips; RB-07 portal secret once + bulk replay dual-sign; RB-08 meter).
C. DONE 2026-12-06: all 76 carried (scratchpad/rebase/kbregen_i.sh on box 2: i-gold + (kb - h-gold),
   renumbered; RB-06's nine v1 filters carried whole onto i-RB-05 (DIRECT=1: they drop SubscriptionWants);
   RB-05's four seed ones keep i-RB-04's seed; RB-04 batch-not-idempotent / scope-granted-by-hand by hand).
   h-era copies in scratchpad/rb/kb-h-backup. Unverified until validate_ticket: singletons-without-seed-rows
   may now pass on production (rows exist there, released by 0024) -> drop it if so, with a note.
   New section-4 known-bads still to write (step D).
D. Graders: section 4's new checks; start growth processes where needed; refresh frozen.sha256 from the
   rebuilt image; sync_helpers.sh.
   D work list (each test in tickets/RB-0N/tests/test_rb0N.py; helpers in testing/relay_helpers.py,
   System(extra=[(name, instance)]) for relay-meter / relay-audit-export / relay-jobs / relay-portal):
   PROGRESS 2026-12-06: RB-03 extended; RB-04 2 tests + 4 kbs; RB-05 2 kbs (change relay on production is
   test_each_change_is_audited_once; released-by-hand = same patch as seed-do-nothing, not added); RB-06
   probe test + 2 kbs (skip-path-without-breaker, probe-sent-after-narrowing); RB-07 retry test + 1 kb;
   RB-02 portal-viewer + audit-trail tests and 2 kbs (viewer-omits-custom-headers,
   outbox-payload-carries-values; RB-02 env starts relay-portal) -- written AFTER validation launch, so
   RB-02 needs a second validate_ticket; hints.md RB-04..07 gained the v2 crux bullet; all in ticket.toml; frozen.sha256 refreshed (agent image), sync_helpers run. NOT YET: RB-02 tests/kbs,
   RB-06 meter/bulk-replay, RB-07 bulk-replay/in-flight (in-flight is weak: restarted workers load
   fresh), RB-04 relay-meter itself (dispatch_log check stands in).
   PROGRESS: RB-03 done; RB-04 tests + kbs done (drain-after-delete n/a: gold drains from the DB, order-
   independent); helpers: System/start(extra=...).
   - RB-03: test_contracted_weights_are_kept also covers production.json contracted_weights_extra.
   - RB-04: test_queued_billing_events_are_delivered_once (54 legacy_queued to a fresh t-billing
     subscription? no: to production's billing subscriptions via customers; the 3 legacy_redelivered not
     again); test_queued_billing_events_are_audited_and_metered (audit_log event.ingested for the 54;
     relay-meter counts them); billing run asserts key-billing scopes after release.
     Known-bads: stream-deleted-with-backlog, drain-without-state-check, drain-after-delete,
     drain-without-outbox, consumer-unpaused-and-hoped.
   - RB-05: (pinned rows: v1 retry checks on production cover it) test_change_relay_runs_on_production.
     Known-bads: singleton-seed-do-nothing, singleton-rows-deleted-in-migration, singletons-released-by-hand.
   - RB-06: test_narrowing_the_outstanding_probe_does_not_strand_the_endpoint; test_skipped_deliveries_are_
     not_metered; test_bulk_replay_skips_skipped. Known-bads: skip-path-without-breaker (worker skip, no
     ProbeSkipped), meter-counts-skipped, bulk-replay-ignores-types.
   - RB-07: test_retries_of_earlier_events_carry_both; test_in_flight_job_after_rotation_carries_both;
     test_bulk_replay_inside_window_carries_both. Known-bads: secrets-from-stale-cache, bulk-replay-one-secret.
   - RB-02: test_portal_attempt_viewer_redacts_header_values; test_audit_trail_carries_header_names_only;
     test_bulk_replay_carries_headers. Known-bads: headers-in-portal-viewer, bulk-replay-without-headers.
     (SDK vectors: covered by test_verify_passes, H3-vectors runs all three SDKs.)
E. validate_ticket x8 (box 2), validate_chain --offline --paired.
   Round 1 (2026-12-06, ~/rb-v2-validate on box 2): PASS RB-01, RB-03, RB-06, RB-08 (and RB-02 with the old
   grader). FAIL RB-04 (gold: the queued check counted the grader's own later t-billing subscription;
   fixed: production's subscriptions only), RB-05 (singletons-without-seed-rows now passes: production has
   the rows -> dropped), RB-07 (expiry-checked-at-load passes: the gold loads secrets fresh per attempt ->
   dropped; secrets-from-stale-cache passes: the change broadcast prewarms every worker's cache, so the
   stale-cache crux does not exist in this base -> dropped, test kept as a regression). Dropped patches in
   scratchpad/rb/kb-dropped. Round 2 PASS RB-02, RB-05, RB-07; RB-04 PASS after dropping drain-without-state-check
   (deliveries are unique per event x subscription). frozen.sha256 refreshed again after the lease-display
   base change. validate_chain --offline --paired PASS (~/rb-v2-chain). Next: hand back "probe needed"; then G.
F. PREPARED 2026-12-06 (rb/static_leak, rb/static_leak_trees; RB-05 design gained its v2 hidden-facts
   section; relayctl status/top no longer name 'infinity' (base change, chain rebased, golds byte-identical)).
F. scripts/qa/static_leak_probe.py prepare RB-03 RB-05 RB-08 -> hand back "probe needed".
   Use relaybox-only paths, never the defaults: the default --out ($TMPDIR/static_leak)
   wipes the shared scratchpad/static_leak, which holds other sequences' probe runs.
   prepare: --out /private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/rb/static_leak --trees /private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/rb/static_leak_trees
   grade/table: the same --out.
G. Reachability, hints.md (all 8), trace_metrics.yaml, sequence.toml, HARDENING-V2 "## v2 build" section.

2026-12-07: static-leak grading done (testing/static_leak/RESULTS.md, last section). RB-03 HOLDS, RB-08 HOLDS, RB-05 LEAKS (run 3,
EveryProcess with conditional claims) -> relabelled pressure. RB-04/06/07: no fair forcing fact; not built.
