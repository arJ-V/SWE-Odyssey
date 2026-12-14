# pagerline

<!-- sequence: pagerline | ticket prefix: PL | tool: slogen -->

Status: design for the owner's review, 2026-12-06. Nothing is built. Written to the version 2
rules (HARDENING.md section 7, including the relaybox-pilot rule that every forced crux must
defeat the generic over-fix) and PRINCIPLES 6-7 as amended (7.8 judged by patch pass rate). This
is the first observability sequence, and the first compose sequence whose production lives mostly
in a time-series database, an alert manager and a dashboard server rather than in a SQL database.

| | |
|---|---|
| Sequence id | `pagerline` |
| Ticket prefix | `PL` |
| Tool | `slogen` (Python, in the repository; graders run the start tree's copy) |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)); five reset services: `prometheus`, `alertmanager`, `grafana`, `db`, `peers` |
| Processes in main | the product services and the house services, started by `slogen up` from the tree: `checkout-api`, `search-api`, `catalog-api`, `cart-api`, `courier-dispatch`, `payments-worker`, `pagebridge`, `rota`, and `statsd-exporter` until PL-05 |
| Language | PromQL and YAML (SLO specs, rules, routing, dashboards); Python 3.12 (services, `slogen`, the house metrics library) |
| Time budget | 1800 s per ticket; verifier 900 s |

## 0. Summary

- **System.** The observability and on-call platform of Larder, an invented online grocery
  company. One monorepo holds:
  - six small product services instrumented with the house metrics library;
  - `pagebridge`, the Alertmanager webhook receiver, which resolves the on-call person from
    `rota` and pages, files tickets or posts to chat through three vendors;
  - `rota`, on-call schedules, layers and overrides;
  - `slogen`, the house tool. It compiles SLO specs into recording rules and multi-window burn
    alerts, compiles routing into the Alertmanager config, compiles dashboards as code into
    Grafana, lints, runs rule and routing tests, deploys, replays alert rules over the
    Prometheus history, computes monthly SLO reports, and keeps a ledger of live operations.
- **Production is a month of history and the live state of three servers.** The wall holds:
  - Prometheus TSDB blocks for 2026-10-27 to 2026-12-01, with the incidents the requests quote,
    the edge vendor's metrics, the statsd exporter's metrics and the `ALERTS` series;
  - Alertmanager's silences (a snapshot seeded at start with fixed ids and times relative to the
    reset);
  - Grafana's database, with dashboards edited in the UI and one built only in the UI;
  - Postgres: rota's schedules and overrides, the API client registry, CD's deploy events, the
    notification log, the people directory and the ops ledger;
  - the vendors' real behaviour, in a hidden `peers` service.

  All of it is generated outside `environment/repo` and lives in `environment/platform/`, which
  main never mounts.
- **Deterministic time.** Prometheus and Alertmanager run on the real clock. No check waits for a
  live rule evaluation. Alerting outcomes are graded three ways, each deterministic:
  1. `slogen replay` evaluates the compiled rules over the fixed history at fixed steps;
  2. `promtool test rules` with fixture series;
  3. alerts posted straight to Alertmanager, whose suppression status the API reports at once.

  `rota` and `pagebridge` use a platform clock in Postgres, as relaybox does.
- **Cruxes.** All seven tickets after the placebo have a forced crux: a production value
  without which the fix cannot be written. Each one lists the over-fixes a careful reader writes
  from the code and ADRs, and each over-fix fails an L check because of a production row: a mirror
  slot a blanket regex counts, a kiosk a copied allowlist drops, an unrelated alert a blanket
  deploy silence hides, a UI panel a force-deploy wipes, a maintenance silence a blanket expiry
  kills. Several requests carry a **verification anchor**: a number a requester quotes (a
  monthly report figure, a notification count), which the agent's own replay meets only with the
  right production values. PL-01 is the static placebo.
- **Size.** About 1.25 M characters of real code, tests and docs (section 7). Build cost is L,
  about 18-24 agent-days.

## 1. The system

Larder sells groceries for same-day delivery. The observability team (`obs`) owns this
repository's platform half: the metrics library, SLO specs and rules, routing, dashboards,
`pagebridge`, `rota` and `slogen`. Product teams own their service code, which lives here too:
`checkout` (checkout-api, cart-api), `discovery` (search-api, catalog-api), `logistics`
(courier-dispatch) and `payments` (payments-worker). The network team owns the edge, a vendor
proxy, Gatewise, whose exporter Prometheus scrapes. Finance and product read the monthly SLO
report.

### 1.1 Stack and pins

| Piece | Pin | Notes |
|---|---|---|
| Prometheus | 3.5.x LTS (`prom/prometheus`, by digest), binaries copied into the `prometheus` target | `promtool` 3.5.x in main too (agent, graders' frozen copy) |
| Alertmanager | 0.28.x (`prom/alertmanager`, by digest) | `amtool` 0.28.x in main |
| Grafana OSS | 11.6.x (`grafana/grafana-oss`, by digest), SQLite | the newest 11.x line; 12's schema v2 stays off |
| Postgres | 16.x alpine | rota, pagebridge, ledger, platform tables |
| statsd_exporter | 0.28.x binary in `/opt/pagerline-tools/bin` | run in main by `slogen up` until PL-05 |
| Python | 3.12, venv `/opt/pl-venv` (offline, pinned: `prometheus_client` 0.21, `psycopg[binary]` 3.2, `PyYAML`, `httpx`, `jsonschema`, `pytest`, `ruamel.yaml`) | product services, `slogen`, house services |
| Grader venv | `/opt/atlas-grader`: pytest, PyYAML, `httpx`, `psycopg[binary]` | graders read every server with their own client |
| Peers | the platform's own Python service, `peers` target (Alpine) | behaviour file hidden |

Exact patch versions are fixed once in P0 and recorded in `sequence.toml` comments and the
Dockerfile.

### 1.2 Components at the base

| Component | What it is | Where |
|---|---|---|
| `prometheus` | Prometheus 3.5 with the history blocks restored at start; scrapes main's processes and the edge exporter on `peers`; rule files and scrape config pushed by `slogen deploy` through the config agent (2.1) | reset service |
| `alertmanager` | Alertmanager 0.28; config pushed by `slogen deploy` through the config agent; silences restored at start; one webhook receiver, `pagebridge` (`http://main:8110/v1/alertmanager`) | reset service |
| `grafana` | Grafana 11.6, SQLite DB restored at start; one Prometheus datasource, uid `prom-main` | reset service |
| `db` | Postgres 16: schemas `rota`, `bridge`, `ledger` (builder-owned) and `platform` (NOLOGIN-owned: `api_clients`, `people`, `deploy_events`, `sim_clock`) | reset service |
| `peers` | Pagerco (pager vendor), Tixq (ticket queues), the chat webhook, and Gatewise's live exporter | reset service, hidden behaviour |
| `checkout-api` :8101, `search-api` :8102, `catalog-api` :8103, `cart-api` :8104, `courier-dispatch` :8105, `payments-worker` :8106 | Python HTTP services on `larder_http` and `larder_metrics`: real domain code (quotes, carts, catalog images, courier assignment, charges and payouts against a stub provider), `/metrics`, `/healthz` | main |
| `pagebridge` :8110 | Receives Alertmanager webhooks. For `page`: resolve the team's schedule in `rota` at platform time and send to Pagerco; escalate after the policy's timeout. For `ticket`: create a Tixq ticket in the team's queue. For `info`: post to chat. Every attempt and the vendor's answer go to `bridge.notifications` | main |
| `rota` :8111 | Schedules with layers, rotations, restrictions and overrides; escalation policies; `GET /v1/schedules/<name>/oncall?at=` | main |
| `statsd-exporter` :9102 (UDP :9125) | Pinned binary with the repository's mapping; four legacy statsd calls feed it | main, until PL-05 |
| `slogen` | `slogen/` package, wrapped by `bin/slogen` (`/opt/pl-venv/bin/python -m slogen`) | main |

**`slogen` subcommands at the base.**

- `compile`, `lint`, `test` (promtool over `tests/rules/` and the compiled rules), `test-routing`
  (amtool over `routing/tests/`), `verify` (all four);
- `deploy [--all | --component db|rules|alertmanager|dashboards|ops|services]`, `up`, `down`,
  `status`;
- `replay --alert <name>|--slo <name> --from --to [--step 30s]`: the compiled alert rules over the
  history, printing firing intervals;
- `replay-notify --from --to [--silences live|none|<id,...>]`: replay, then routing, inhibition,
  silences and the on-call at each moment, printing who would have been notified of what;
- `report --month YYYY-MM [--slo <name>]`: SLO compliance from the history;
- `metrics series|labels|values <metric> [<label>]`, `metrics query <promql> [--at]` (the
  Prometheus API);
- `clients list|show` (`platform.api_clients`);
- `deploys list [--service] [--month]` (`platform.deploy_events`);
- `oncall who <schedule> [--at]`, `oncall schedules`, `oncall overrides <schedule>`;
- `silence list|show|create|expire`;
- `dash list|drift|pull <uid>|diff <uid>`;
- `notifications list [--team] [--since]` (`bridge.notifications`);
- `test-notify --team <t> --severity page|ticket|info [--label k=v ...]`: one synthetic alert
  through Alertmanager, pagebridge and the vendor, printing pagebridge's record;
- `sim-traffic <service> --profile <name>`: drives a live service;
- `ops list|show|run`;
- `clock show|advance` (the platform clock).

### 1.3 House mechanisms (gate: `slogen verify`)

Every finding is one line, `FAIL <rule>  <where>: <what>`, then `verify: N rule(s), M finding(s)`
on stderr and exit 1. A finding names the rule and the place, never the fix.

- **H1 Metrics registry and presets (ADR 0001, 0002).** Every metric a house service emits is
  declared in `metrics/registry.yaml`:
  - name `house_<service>_<subsystem>_<unit>[_total]`;
  - type, labels, owner;
  - for histograms, a preset from `metrics/buckets.yaml`.

  `larder_metrics` refuses an undeclared name when the process starts. Metrics the house reads but
  does not emit (the edge, the statsd exporter, `up`) are declared in `metrics/external.yaml`.
  Every selector in an SLO spec, rule or dashboard must name a declared metric.
  ```
  FAIL M-registry  services/payments/worker/metrics.py:14: metric house_payments_charges_total not in metrics/registry.yaml
  FAIL M-preset    metrics/registry.yaml#house_payments_charge_duration_seconds: histogram without a preset
  FAIL M-ref       dashboards/checkout-overview.dash.yaml#panel 7: selector names undeclared metric statsd_checkout_card_declined_total
  ```
- **H2 SLO compiler (ADR 0003, 0004, 0014).** `slo/<service>.yaml` declares SLOs:
  - an objective, a 28-day window and owner;
  - an SLI of kind `edge-availability` (the Gatewise metric, filtered by `upstream` and
    `consumer`), `service-availability` (the service's request counter) or `latency` (the
    service's histogram at a threshold that must be a bucket boundary).

  `slogen compile` writes:
  - recording rules for the SLI ratio over 5m, 30m, 1h, 2h, 6h, 1d and 3d;
  - the report pair `slo:<name>:good` and `slo:<name>:total`, the form `slogen report` reads;
  - two alerts per SLO: `<Name>BurnFast` (14.4x over 1h and 5m, `severity: page`) and
    `<Name>BurnSlow` (6x over 6h and 30m, `severity: ticket`), labelled `kind: symptom`;
  - an SLO dashboard `slo-<name>`.

  Synthetic traffic never counts (ADR 0011). The compiler adds `synthetic!="true"` to service
  SLIs. Hand-written rules may not use burn factors.
  ```
  FAIL S-threshold  slo/search.yaml#search-latency: threshold 0.4 is not a bucket of preset latency_api
  FAIL S-hand-burn  rules/cart/legacy.yaml#CartFastBurn: burn-rate factor in a hand-written alert
  FAIL S-runbook    slo/search.yaml#search-availability: runbook runbooks/slo/search-availability.md missing
  ```
- **H3 Alert ownership and routing (ADR 0005, 0006, 0007).**
  - Every alert carries `team`, `service`, `severity`, `kind` and a `runbook_url` that exists.
  - `routing/teams/<team>.yaml` names the team's schedule in `rota`, its Tixq queue and its chat
    channel.
  - `routing/policy.yaml` maps severities and kinds to receivers.
  - `routing/inhibitions.yaml` holds the inhibition rules, beside the routes.

  `slogen compile` writes `alertmanager.yml`, and `slogen test-routing` runs the matrices in
  `routing/tests/` through `amtool config routes test`.
  ```
  FAIL A-owner   rules/courier/causes.yaml#CourierSpoolFull: no runbook_url
  FAIL A-team    rules/payments/causes.yaml#PaymentsPayoutQueueBacklog: team payments has no routing/teams/payments.yaml
  FAIL R-matrix  routing/tests/discovery.yaml:12: {team=discovery,severity=page,kind=symptom} routed to discovery-tickets, want discovery-page
  ```
- **H4 Live ledger (ADR 0010).** Deploy changes rules, config, dashboards and schema. A live change
  it cannot make is an ops step `ops/NNNN_<name>.yaml`, applied once, in order, by `deploy
  --component ops`, and recorded in `ledger.ops_applied`. Kinds:
  - `silence.create` and `silence.expire {id}`;
  - `grafana.adopt {uid, version}` (a UI-made or UI-edited dashboard becomes code-owned at that
    live version) and `grafana.delete {uid}`;
  - `rota.override`;
  - `sql` (builder-owned schemas only);
  - `python`, naming an op registered in `slogen/ops/registry.py`.

  Applied steps are pruned from the tree. Their numbers are never reused, and `slogen ops list`
  shows the full ledger. Deploy refuses a step numbered at or below the highest applied one.
  ```
  FAIL O-number   ops/0012_expire.yaml: number 0012 already used by applied step 0012 (see slogen ops list)
  FAIL O-kind     ops/0031_cleanup.yaml: kind silence.expire_matching is not a ledger kind
  ```
- **H5 Dashboards as code (ADR 0009).** `dashboards/*.dash.yaml` compile to Grafana JSON. Each
  deployed dashboard carries the tag `as-code` and records the version deploy last wrote, in
  `ledger.dashboards`. Deploy never overwrites a dashboard edited in the UI since then. It prints
  the following and skips the dashboard:
  ```
  DRIFT dashboard cart-overview: edited in the UI by li.w (version 9, deployed 7); not overwritten (slogen dash drift)
  ```
  A UI edit is adopted before a release changes that dashboard: `slogen dash pull <uid>` writes
  the live JSON back into the house YAML, and an ops step `grafana.adopt {uid, version}` records
  the live version the code now owns (deploy writes over it only while the live version is still
  that one). Every dashboard that charts house metrics
  is code. Panels name declared metrics only (`M-ref`).

### 1.4 House conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Release equals upgrade: production is the previous release plus history; a release is rehearsed with `slogen deploy --rehearse`, which builds scratch copies (a scratch Postgres database from the production template, a scratch Grafana folder, a dry-run Alertmanager config check) | ADR 0010; graders' release model |
| C2 | Compile is hermetic: it reads only the repository. It never queries Prometheus, Grafana, Alertmanager or Postgres | ADR 0016; graders compile the grading copy as `nobody` with no network |
| C3 | Business time for rota and pagebridge is the platform clock (`platform.sim_clock`); Prometheus and Alertmanager run on real time | ADR 0013 |
| C4 | Silences of page alerts are of two kinds: a maintenance window (comment starts with a `MAINT-` ticket, at most 8 h), or a known issue (an `INC-` ticket, exact matchers only, at most 7 days) | ADR 0008; `slogen silence create` refuses otherwise. The Alertmanager UI does not |
| C5 | Edge pops map to regions in `metrics/external.yaml` (`ams1`, `fra1` → `eu-west`; `iad1`, `ord1` → `us-east`); service targets carry `region` from the scrape config | ADR 0004 |
| C6 | Notifications: one Pagerco event per Alertmanager group, `dedup_key` = the group key; Tixq tickets carry `component` (the alert's `component` label, else its `service`) | ADR 0012, `pagebridge/vendors/` |

## 2. The platform

### 2.1 Services in the compose file

All five services have their data on `tmpfs`, read-only binds of their production files from
`environment/platform/<service>/`, `platform_net` only, a healthcheck with a 1 s interval, and an
image pinned by digest. `main` is as in toy-compose (guard, `/shared` read-only, `agent_net` plus
`platform_net`, no socket).

- **`prometheus`** (Dockerfile target `prometheus`: Alpine, the official binaries, Python 3 for
  the config agent):
  1. `cp -a /etc/pl-prom/blocks/. /prometheus/` (history blocks, about 60-90 MB);
  2. start the config agent `cfgd` on :9091;
  3. `exec prometheus --storage.tsdb.path=/prometheus --storage.tsdb.retention.time=3650d
     --config.file=/run/prom/prometheus.yml --web.listen-address=:9090`, with no lifecycle and no
     admin API, so nobody can delete series.

  The production `prometheus.yml` and rule files are restored from the platform's copy of the base
  release.
- **`alertmanager`** (target `alertmanager`: Alpine, the official binary, the config agent, and
  `silence-seed`, a small Go program built against Alertmanager's own `silencepb`):
  1. `silence-seed /etc/pl-am/silences.yaml /alertmanager/silences` writes the snapshot, with fixed
     ids and times relative to now (P5);
  2. start `cfgd`;
  3. `exec alertmanager --storage.path=/alertmanager --config.file=/run/am/alertmanager.yml
     --web.config.file=/run/am/web.yml`. Basic auth has users `builder` and `verifier`, written
     by the hook (P7).
- **`grafana`**: `cp /etc/pl-grafana/grafana.db /var/lib/grafana/` and provisioning of the
  datasource only (dashboards come from the database), then the stock entrypoint. The admin
  password exists only in the container.
- **`db`**: `initdb/` restores `30-production.dump` into a template database `pl_production`
  (`datistemplate`, `datallowconn = false`) and creates `pagerline` from it with `STRATEGY
  FILE_COPY`, as relaybox v2 and the workdock review prescribe.
- **`peers`** (target `peers`: Alpine, Python): one process on :8080 serving `/pagerco/`,
  `/tixq/` and `/chat/`, and Gatewise's live exporter on :9301. Its behaviour comes from
  `/etc/pl-peers/behaviour.yaml` (read-only bind). Its request log is on tmpfs. A control API
  (`/_control/*`) needs a token that only the verifier gets.

**The config agent (`cfgd`).** Prometheus and Alertmanager read configuration from files, and main
cannot write into another container's tmpfs. The platform therefore puts a 300-line agent beside
each server. This is the pattern of a Mimir-style ruler and config API, or a config-reloader
sidecar:

- `GET /v1/files` and `GET /v1/files/<name>`;
- `PUT /v1/files/<name>`: validate with `promtool check rules|config` or `amtool check-config`,
  write atomically, send SIGHUP, confirm the reload in the server's `/-/ready` and its
  config-reload metric, and return the validator's or server's message on failure;
- `GET /v1/history`: pushes since the restart (who, when, sha256).

It authenticates with a bearer token from the hook. It belongs to the platform, so its source is
not in the repository; its API is documented in `docs/platform/cfgd.md`, as any vendor API would
be.

### 2.2 Identities (`environment/platform/credentials`)

`issue builder <dir>` writes `credentials.env` with:

- `PG*` for role `builder_<hex>` (member of `pl_builder`);
- `PROM_URL`;
- `AM_URL`, `AM_USER`, `AM_PASSWORD`: a new bcrypt line written into `web.yml` with
  `odyssey-service write alertmanager`, which needs no reload (P7);
- `CFGD_PROM_TOKEN`, `CFGD_AM_TOKEN`: written into each agent's token file, then HUP;
- `GRAFANA_URL`, `GRAFANA_TOKEN`: a new service-account token with role Editor, made through
  `docker exec grafana` against the local API with the in-container admin password.

`issue verifier <dir>` writes the same with a superuser-free reader role (`pg_read_all_data`), a
Grafana Admin token, the peers control token and Alertmanager's `verifier` user. `revoke
verifier`:

- deletes the Grafana service account;
- drops the Postgres role;
- removes the web.yml line and the peers token.

A restart restores every server from production, which holds no identities, so tokens copied
into the experienced arm's home are dead after a reset.

### 2.3 Reset and grade-reset

`[platform] reset = ["prometheus", "alertmanager", "grafana", "db", "peers"]`. A restart is the
reset. Setup then:

1. rebuilds `/app`;
2. runs `bin/slogen deploy --all`:
   - migrations for `rota`, `bridge` and `ledger`;
   - compile, then push rules and scrape config to Prometheus and the config to Alertmanager;
   - dashboards, subject to the drift guard;
   - earlier tickets' ops steps (numbers above the production ledger's 0023);
   - `slogen up` of the main processes.

Every ticket sets `[grading] reset_services = true`, so grading starts from production again.
Expected restart-to-healthy time is 25-40 s, dominated by Prometheus opening the blocks and
Grafana's migrations check (P15).

### 2.4 How production is seeded behind the wall

Everything below is built by `environment/platform/production/build.py`, which is outside the
repository and seeded, so its output is the same on every run. Its inputs are the base repository
(for the base release's compiled rules, routing and dashboards) and `production/world.yaml`,
which is the answer key. Neither enters the `main` image.

1. **Traffic model.** A per-minute model of every service, by pop or region, instance, route,
   consumer and outcome over 35 days. It has diurnal and weekly shape, releases taken from the
   deploy calendar, and the incidents of section 5. It emits:
   - house metrics as the base library emits them (counters, classic histograms with the presets,
     the `caller` and `synthetic` labels);
   - Gatewise's `gatewise_upstream_requests_total{pop, upstream, code_class, consumer}`,
     `gatewise_upstream_duration_seconds` (a histogram including network time) and
     `gatewise_pop_health{pop}`;
   - the statsd exporter's `statsd_*` series;
   - `up` with the scrape gaps.
2. **History blocks.** OpenMetrics at 30 s resolution, through `promtool tsdb create-blocks-from
   openmetrics` with 24 h blocks (P1, P2). Then:
   - the base release's compiled recording rules are evaluated into blocks with `promtool tsdb
     create-blocks-from rules` against a scratch Prometheus;
   - `ALERTS` and `ALERTS_FOR_STATE` are computed by the same replay engine `slogen` uses, from
     the base release's alert rules, and written as blocks. The history therefore shows exactly
     what production's rules did, bugs included.
3. **Notification log.** The base release's routing, inhibitions, the silences active at the time
   and rota's resolution, applied to that `ALERTS` history, give `bridge.notifications`. This is
   what pagebridge sent and what each vendor answered.
4. **Postgres dump.** `rota` (schedules, layers, overrides, escalation policies), `people` (with
   two deactivated users), `api_clients`, `deploy_events`, the notification log, `ledger`
   (`ops_applied` 0000-0023 and `dashboards`), and the platform clock at 2026-12-01T09:00Z.
5. **Grafana DB.** A scratch Grafana gets the base release's dashboards through the base's own
   deploy. Then the UI history of section 5 is replayed through the HTTP API as the named users,
   so versions, `updated_by` and the version history are real. Then the SQLite file is copied
   out.
6. **Silences.** `silences.yaml` gives each silence a fixed id, matchers, `createdBy`, comment, and
   start and end offsets from the reset. It is not a snapshot, because Alertmanager keeps
   absolute times (P5).
7. **Peers.** `behaviour.yaml`.

**Consistency tests** (`environment/platform/production/tests/`, run by `compile_atlas.py check`
through the sequence's own hook):

- `test_world_arithmetic.py` recomputes every number a request quotes (report figures,
  notification counts, firing times) from the blocks with the base and reference rules;
- `test_history_matches_base.py` replays the base rules and compares with the `ALERTS` blocks;
- `test_dump_matches_migrations.py` checks the dump against the base migrations.

A base change that would alter history fails loudly at check time.

**Leak hygiene.** `production/`, `world.yaml`, the blocks, the dump, the Grafana DB, the silences
and the behaviour file are all under `environment/platform/`. The repository's `db/seed/dev/`
holds a development fixture only:

- one dev team;
- one dev schedule;
- clients `cl_dev001`-`cl_dev003`.

`slogen dev seed` loads it. Section 13 gives the `rg` list.

### 2.5 Grader trust

1. **Trusted tool.** The grader copies `slogen/` from `ATLAS_START_REPO` into the grader
   account's 0700 run home (`plgrader`, uid 2121). It runs it with the frozen venv
   `/opt/pl-grader/venv` and frozen `promtool` and `amtool`, all checked against the manifest in
   `tests/`. The grading copy's `slogen` runs only as `nobody`, as system under test, where a ticket
   adds a subcommand (PL-04's `deploy-silence`).
2. **Previous release.** The trusted `slogen deploy --repo $ATLAS_START_REPO --all --no-up` runs
   with the builder identity.
3. **Upgrade.**
   - The grading copy's `slogen compile` runs as `nobody`, with no network (C2: compile is
     hermetic), into a grader-owned output directory.
   - The trusted deploy pushes that output: rules, config and dashboards under the drift guard.
     It applies the grading copy's migrations and ops steps as data. A `python` op runs the
     grading copy's code as `nobody` with the builder identity.
   - The grader spawns the main processes from the grading copy as `nobody`.
4. **Checks** read every server with the verifier identity through the grader venv's own
   clients:
   - replays and reports run the trusted engine over the grading copy's compiled rules (data);
   - routing uses the frozen `amtool` against the compiled `alertmanager.yml`;
   - inhibition and silence matching use the trusted engine;
   - the expected on-call comes from the start tree's rota logic over production rows;
   - live notifications are read from `peers` with the control token.
5. **House facts from the start state, never from the tree.** Production ids are read after
   grade-reset (silence ids, dashboard uids and versions, client ids, deploy times, schedules).
   Report targets are the numbers the requests quote. Nothing the grader expects is computed by
   the agent's code.
6. **Gate integrity.** The trusted `slogen verify --repo <grading copy>` runs the start tree's lint
   and tests over the grading copy. Where a ticket extends lint, the grading copy's lint runs as
   `nobody` on fixtures. `tests/rules/` and `routing/tests/` may gain cases, never lose them: the
   grader compares them with the start tree.

### 2.6 Protected writes

| Write | Fake it enables | Prevention |
|---|---|---|
| `slogen` in the tree (replay, report, verify) | A replay that says "pages", a report with the quoted number | Graders run only the start tree's engine; the grading copy's code runs as `nobody` and produces data |
| TSDB history | Rewritten incidents | No admin or remote-write API; blocks restored at grade-reset |
| Alertmanager silences, Grafana dashboards, rota rows made by hand | Passing with live state no release ships | Grade-reset, then previous release and upgrade; only ops steps reach grading |
| The ops ledger table | Marking a step applied | Restored at grade-reset; the grader's upgrade applies steps itself |
| `platform.*` tables (clients, people, deploy events, clock) | A redefined client, a moved deploy | NOLOGIN owner; builder reads only; `clock_advance` only forward |
| `routing/tests/`, `tests/rules/` | Dropping the case that fails | Compared with the start tree; additions only |
| `peers` | Claiming a page was delivered | Builder has no control token; graders read peers' own log |
| `/opt/pl-grader`, frozen promtool and amtool | Lenient tools | Manifest in `tests/`; trusted runs in `plgrader`'s 0700 home (PLATFORMS.md known limit: the agent is root in main) |
| Grader inputs | Pre-created fixtures | Fresh `pl-grade-<uuid>` alert labels, teams and dashboard folders |

## 3. Platform facts to probe (P-list)

Phase 1 writes `sequences/pagerline/testing/fact_probes/P*.py` and runs them against the built
images.

| Id | Fact | Used by | Fallback |
|---|---|---|---|
| P0 | The pinned set (Prometheus 3.5, Alertmanager 0.28, Grafana 11.6, statsd_exporter 0.28, Postgres 16, Python 3.12 venv) builds offline for amd64 and arm64; `promtool` and `amtool` run in main | all | Prometheus 2.55 / Alertmanager 0.27 (then P2 changes, see there) |
| P1 | Blocks from `promtool tsdb create-blocks-from openmetrics`, copied into an empty tmpfs data dir, are opened by Prometheus 3.5 at start. All samples are queryable at their historical timestamps with `retention.time=3650d`. Nothing is deleted or rewritten by start-up compaction. Open time is 15 s or less for 35 days at 30 s on about 2,500 series | the wall, every L check | 60 s resolution (halves size and open time); burn windows keep 5 samples per 5 m |
| P2 | `le` and `quantile` values: Prometheus 3 normalizes scraped classic-histogram `le="1"` to `le="1.0"`. Probe whether backfilled OpenMetrics is normalized the same way, so that one selector matches history and live data | H2, PL-03, PL-06 | The generator writes normalized float strings (`"1.0"`, `"0.25"`), and the compiler always emits float form |
| P3 | `query_range` over historical blocks gives identical results across restarts and hosts (same blocks, same step, same `rate` extrapolation) | replay, report, every L check | None needed; probe 5 restarts |
| P4 | History ending 2026-12-01 and a head starting at real now coexist. No overlap or out-of-order error, and queries across the gap return no samples rather than errors | the wall | Shift history so it ends exactly at block boundaries |
| P5 | Alertmanager 0.28 loads a silences snapshot written before start (by `silence-seed`, using `silencepb`), keeping ids, `createdBy`, comments and matchers. Future `startsAt` gives state `pending`. An expired silence inside retention shows as `expired`. `silence-seed` writes times relative to now | PL-04, PL-08 | Seed through the API after start: ids then change at every reset, so ops steps name silences by a `MAINT-` comment key (`silence.expire {comment_key}`), and graders resolve ids at grade time |
| P6 | `GET /api/v2/alerts` reports `status.state`, `silencedBy` and `inhibitedBy` within 1 s of a `POST /api/v2/alerts`, for inhibitions whose source alert was posted in the same call | PL-01, PL-04, PL-08 live checks | Poll with a 10 s deadline |
| P7 | Alertmanager's `--web.config.file` (exporter-toolkit) is re-read on each request, so the hook can add and remove bcrypt users without a restart | identities | Restart `alertmanager` in `issue` (adds about 2 s to reset) |
| P8 | `amtool config routes test` on the compiled config is deterministic. An inhibition with `equal: [region]` does not inhibit a target that lacks `region` when the source has it (the empty value is not equal) | PL-01, PL-08 | None needed; it is documented behaviour, probed for the exact output `slogen test-routing` parses |
| P9 | Grafana 11.6 opens a seeded `grafana.db` copied into tmpfs, with dashboards, versions, folders, users, annotations and the datasource uid. `POST /api/ds/query` evaluates a panel's PromQL against `prom-main` at a given time range | PL-05 | Seed by API replay at start (about 10-20 s more); versions and `updated_by` are then made by API calls as the named users |
| P10 | `POST /api/dashboards/db` with `overwrite: false` and a stale `version` returns 412 `version-mismatch`. This is the drift guard deploy relies on | H5, PL-05 | Deploy compares `version` from `GET /api/dashboards/uid/<uid>` with `ledger.dashboards` before writing (already its second check) |
| P11 | Prometheus in `prometheus` scrapes `main:<port>` over `platform_net`, with target labels (`service`, `instance`, `region`) from the pushed scrape config; a pushed config error leaves the old config running and `cfgd` returns the error | all | Give main the alias `apps.pagerline.internal` |
| P12 | `promtool test rules` 3.5 runs a 40-case file in 3 s or less. Its alert evaluation agrees with `slogen replay`'s `for` emulation on the fixture series | H2, every rule check | Graders use promtool only for fixtures and replay only for history; the two never judge the same case |
| P13 | The login-shell `PATH` holds `/opt/pl-venv/bin`, `promtool`, `amtool` and `bin/` (`/etc/profile.d/10-pagerline.sh` plus `/usr/local/bin` links). Debian's `/etc/profile` resets `PATH` | all (relaybox's 65 s snag) | None; fix in the image and probe as a login shell |
| P14 | statsd_exporter 0.28 with the repository's mapping turns `checkout.quote` timers into `statsd_checkout_quote_seconds` summaries (`quantile` labels, ms to s) | PL-05 | None needed; the mapping file is the repository's |
| P15 | The five services restart to healthy in 40 s or less on 2 CPUs. Resident memory is Prometheus 700 MB or less, Grafana 250 MB, Alertmanager 60 MB, Postgres 150 MB and peers 60 MB, so two trials fit the 8 CPU / 15.6 GB local box | budgets | Prometheus `--storage.tsdb.head-chunks-write-queue-size` defaults; drop history to 28 days |
| P16 | The platform clock in `db` (`platform.sim_clock`, `clock_advance`) as in relaybox P8 | rota, pagebridge | None; the sequence owns it |

## 4. Fact ledger

Kinds: **H** house mechanism, **C** convention, **P** platform behaviour, **D** repository data,
**W** production (behind the wall; found only in the running system).

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Registry, naming, presets; external metrics | ADR 0001, 0002, `metrics/*.yaml`, gate `M-*` | PL-02 | PL-02 to PL-07 |
| H2 | H | SLO specs, compiled windows and burns, report pair, SLO dashboards, synthetic exclusion | ADR 0003, 0004, 0011, 0014, `slogen/compile/slo.py`, gate `S-*` | PL-02 | PL-02, PL-03, PL-06, PL-07, PL-08 |
| H3 | H | Ownership labels, team files, policy, inhibitions, routing tests | ADR 0005-0007, `routing/`, gate `A-*`, `R-matrix` | PL-01 | all |
| H4 | H | Live ledger, kinds, pruning, numbering | ADR 0010, `slogen ops list`, deploy refusal `O-number` | PL-05 (`grafana.adopt`; the obvious `ops/0001_*` is refused) | PL-05, PL-08 |
| H5 | H | Dashboards as code, drift guard, `dash pull`, `grafana.adopt` | ADR 0009, deploy's DRIFT lines | PL-03 (the SLO dashboard), PL-05 | PL-05, PL-07, PL-08 |
| C1-C6 | C | As in 1.4 | ADRs, gate, tool output | C4: PL-04; C5: PL-02; C6: PL-01 | |
| P1-P16 | P | As in section 3 | experiment | P2: PL-03; P5, P6: PL-04; P8: PL-08; P9, P10: PL-05 | |
| D1 | D | Repository SLOs at the base: checkout availability (service-side), checkout latency (service, 1.0 s on `latency_api`), catalog availability (edge, `upstream: catalog`), courier availability (service); cart's legacy hand-written SLO rules | `slo/`, `rules/cart/legacy.yaml` | PL-02 | PL-02, PL-04, PL-06, PL-08 |
| D2 | D | The house's own synthetic probes use client `cl_5ynth1` and send `X-Larder-Synthetic: 1` | `deploy/synthetics.yaml`, ADR 0011 | PL-02 | PL-02, PL-06 |
| W1 | W | Gatewise upstreams: `checkout-blue` and `checkout-green` (one active, swapped at each checkout release), `checkout-mirror` (mirrored test traffic, whose answers are discarded); `search`, `search-mirror`; `catalog`; `cart-blue`, `cart-green`; `courier-api` | `slogen metrics values gatewise_upstream_requests_total upstream`, the Prometheus API, peers' live exporter | PL-02 | PL-02, PL-03, PL-08 |
| W2 | W | 14 Nov 13:02-13:20: `checkout-blue` (active) unreachable; the edge answered 503 to every checkout request; checkout's own metrics are absent (`up` 0) | replay, `metrics query`, `ALERTS` (nothing fired) | PL-02 | PL-02 |
| W3 | W | 20 Nov 02:00-02:25: a scrape-config push broke checkout's scrape (`up` 0) while the edge shows 100% success | `metrics query up`, `cfgd` history note in `ALERTS` (TargetDown fired) | PL-02 | PL-02 |
| W4 | W | 25 Nov 10:00-10:35: `checkout-mirror` answered 5xx to 60% of mirrored requests | edge series | PL-02 | PL-02 |
| W5 | W | 22 Nov 14:40-14:49: `checkout-green` (active since the 18 Nov release) 25% 5xx | edge series | PL-02 | PL-02 |
| W6 | W | `platform.api_clients`: 14 clients with opaque ids. Shoppers: iOS `cl_a1f3c9`, Android `cl_b20e77`, web `cl_c3d5a1`, kiosk `cl_k4e0b2` (checkout only), Basketly `cl_p71b9d` (white-label checkout). Feeds: Pantrypal `cl_f1d0e2`, ShopCompare `cl_f2aa18`. Internal: indexer `cl_1dx0r9`, ops console, reconciler, riders' app. Synthetic: `cl_5ynth1`. Uptimer `cl_9e04b7`, "legacy uptime checks (2023 contract)", sends no synthetic header. One disabled | `slogen clients list` | PL-03 | PL-03, PL-06 |
| W7 | W | Search's November: ShopCompare's nightly crawl shed with 503 at the edge; the indexer's bulk queries are slow; `search-mirror` errors on 8 Nov | edge and service series by consumer and caller | PL-03 | PL-03 |
| W8 | W | `platform.deploy_events`: November releases (cart 9, checkout 6, payments-worker 4, search 5, catalog 3, courier 4) | `slogen deploys list` | PL-04 | PL-04, PL-07 |
| W9 | W | What a release sets off (`ALERTS` around deploy events). Cart: `TargetDown{job="cart"}`, `CartPodRestarts`, `CourierDispatchQueueStalled`, `CheckoutCartHandoffErrors`, and the false `CartAvailabilityFastBurn` (legacy rule). Payments-worker: `CheckoutPaymentTimeouts`. Checkout: `TargetDown{job="checkout"}`, `CheckoutPodRestarts`. Unrelated alerts inside release windows: `CourierSpoolDiskHigh` (25 Nov 13:40-15:10), `CheckoutDBPoolSaturated` (20 Nov 09:50-10:40). A genuine courier stall without a release: 21 Nov 16:02-16:06 | `replay-notify`, `notifications list`, `metrics query ALERTS` | PL-04 | PL-04, PL-07 |
| W10 | W | 27 Nov 15:30 checkout release really broke checkout for 6 minutes (green, 40% 5xx) | edge series, `notifications` | PL-04 | PL-04 |
| W11 | W | Grafana. `checkout-overview` was edited in the UI by `maya.k` (v14; deployed v12), adding panel "Card declines by reason" on `statsd_checkout_card_declined_total`. `cart-overview` was edited in the UI by `li.w` (v9; deployed v7: thresholds and a units change). UI-only `fin-morning` ("Morning numbers", folder Finance, by `owen.t`) has panels "Card declines yesterday" and "Abandoned carts yesterday" on statsd series. UI-only `scratch-maya` (General) charts nothing of ours | `slogen dash drift`, Grafana API | PL-05 | PL-05 |
| W12 | W | Uptimer `cl_9e04b7` probes checkout's quote route from four pops every minute, day and night, with 1.3-2.0 s answers (cold pricing cache). At 01:00-06:00 it is about half of checkout's traffic. Pointed at checkout on 14 Nov (registry `updated_at`), which is when the night burns began | service series by `caller`, `clients show` | PL-06 | PL-06 |
| W13 | W | 19 Nov 03:10-03:40: a pricing slowdown made shoppers' quotes slow (real impact at night) | service series | PL-06 | PL-06 |
| W14 | W | Tixq queue `PAY` requires `component` from `refunds`, `charges`, `payouts` (in that order) and answers 422 naming them. `CHK`, `DSC`, `LOG` and `OBS` accept any component | `slogen test-notify --team payments --severity ticket` (pagebridge's record of the 422) | PL-07 | PL-07 |
| W15 | W | Rota: schedules `checkout-primary`, `discovery-oncall`, `logistics-primary`, `payments-follow-the-sun` (two layers, EU day and US night), `obs-primary`; escalation policies; overrides, among them `amara.n` covering `jonas.f` on `discovery-oncall` from 29 Nov 18:00 to 23:00 | `slogen oncall schedules|overrides|who` | PL-01 | PL-01, PL-07, PL-08 |
| W16 | W | Alertmanager silences. `s-4471`: `service=~"ca.+"`, comment "MAINT-4471 cart db failover 21:00-23:00", by `noah.w`, extended to 45 days. `s-4490`: `service=~"search|search-indexer"`, MAINT-4490 reindex, active, ends in 5 h. `s-4502`: `service="catalog"`, MAINT-4502 catalog DB upgrade, pending, starts in 3 days, 2 h. `s-4475`: INC-2291 known issue, courier's fast burn (rider-app retry storm), exact matchers, 6 days (allowed by ADR 0008). Two expired silences | `slogen silence list`, `amtool silence query` | PL-04 (seen in replays) | PL-08 |
| W17 | W | 29 Nov: catalog's us-east origin failed 19:10-19:50 (edge us-east pops 100% 5xx for catalog). Gatewise eu-west was degraded 19:00-20:10 (`EdgeRegionDegraded{region="eu-west"}` firing). Catalog's burn fired at 19:12 and was both silenced and inhibited | `ALERTS`, `replay-notify`, `notifications` | PL-08 | PL-08 |
| W18 | W | 12 Nov 14:20-15:05: eu-west edge outage. One page (`EdgeRegionDegraded`); the services' eu-west burns were inhibited | same | PL-08 | PL-08 |
| W19 | W | `bridge.notifications`: 35 days. ISO week 47 (17-23 Nov): 41 pages, 33 of them cause alerts | `slogen notifications list` | PL-01 | PL-01, PL-04 |
| W20 | W | Ledger 0000-0023 | `slogen ops list` | PL-04 | PL-04, PL-05, PL-08 |

**Pretraining test (S4).** General knowledge, carrying nothing: multi-window burn rates,
measuring availability at the load balancer, `rate` and counter resets, `sum` before `rate`,
`absent()`, inhibition `equal`, silences, `histogram_quantile`, blue/green, traffic mirroring,
synthetic traffic exclusion, statsd timers as summaries, Grafana versioning.

What is this system's and carries:

- the compiler's spec format, report pair and dashboard generation;
- the replay, report and replay-notify tools and their semantics (live silences, rota at
  history time);
- the ledger;
- the drift guard and `dash pull`;
- where each kind of production truth lives (edge slots, client registry, deploy events and
  their effects, silences, Grafana drift, Tixq's components);
- that the history is the arbiter of "would it have paged".

## 5. The production world (contents and triggering cases)

Narrative base time 2026-12-01T09:00Z (the platform clock at reset). History covers
2026-10-27T00:00Z to 2026-12-01T09:00Z. All names are invented.

| Area | Contents | Triggering case | Used by |
|---|---|---|---|
| Fleet | checkout, search, catalog and cart with 4 instances (2 per region); courier 2; payments-worker 2 (not scraped: no metrics). Instances are named `<svc>-<region>-<n>` | | |
| Edge | Pops `ams1`, `fra1` (eu-west) and `iad1`, `ord1` (us-east); the W1 upstreams; consumers as W6 | Any SLI that picks upstreams or consumers by guess | PL-02, PL-03, PL-08 |
| Incidents | W2, W3, W4, W5, W10, W13, W17, W18. Search (W7): ShopCompare shedding (worst night 3 Nov), mirror errors 8 Nov, a shopper-facing bad index push 16 Nov 19:20-19:50. Release-window and unrelated alerts (W9): 20, 21 and 25 Nov. Two harmless incidents: a 3-minute catalog blip on 5 Nov; a search latency bump during a reindex on 10 Nov inside a maintenance window | Replays over the given windows | PL-02, PL-03, PL-04, PL-06, PL-08 |
| Traffic mix | Search: shoppers 71%, feeds 18% (crawls 00:00-04:00), indexer 9%, synthetic 2%. Checkout: shoppers (apps and web) 88%, kiosks 6% (store hours), Basketly 5%, Uptimer 1% by day and about 50% at night, synthetic | Report numbers; night burns | PL-03, PL-06 |
| Releases | W8 with blue/green swaps (checkout, cart), rolling restarts (others), and the W9 effects | Replays of release windows | PL-02, PL-04, PL-07 |
| Alerting state | W16 silences; the base routing (severity-based: every `critical` pages); W19 log | Any replay with live silences; blanket expiry | PL-01, PL-04, PL-08 |
| Dashboards | 19 code dashboards (6 service overviews, 6 SLO dashboards, 7 platform), 2 drifted (W11), 2 UI-only | Any release that changes a drifted dashboard; the statsd removal | PL-05 |
| On-call | W15; `people`: 38 people, two deactivated (`r.okafor`, `t.lind`, both removed from every layer) | Expected targets in replays | PL-01, PL-07, PL-08 |
| Vendors | Pagerco: accepts events for known users, dedups by `dedup_key`, and returns `{"status":"success","dedup_key":...}`. Tixq: W14. Chat: accepts | Payments tickets | PL-07 |
| Clients | W6 | | PL-03, PL-06 |

**Report arithmetic** (kept exact by the generator; asserted by `test_world_arithmetic.py`; edge
SLIs counted over every pop):

| SLO, November | Base | Correct | Typical over-fixes |
|---|---|---|---|
| search-availability (edge, `upstream="search"`, shoppers) | n/a | **99.83%** | all consumers 99.24; mirror included 99.71; non-feed consumers (indexer kept) 99.79 |
| search-latency (service, 0.5 s, shoppers) | n/a | **96.4%** | all callers 93.9; synthetic-only exclusion 94.0 |
| checkout-latency (service, 1.0 s) | **97.1%** | **99.6%** (all non-synthetic callers except Uptimer) | Uptimer kept 97.1; search's shopper allowlist copied (no kiosk, no Basketly) 99.84; quote route excluded 99.71; threshold raised to 1.5 s 98.8 |

## 6. House tools and the agent's loop

- **Static loop:** `slogen verify` (about 25 s: compile 6 s, lint 4 s, promtool 8 s, amtool 5 s).
- **History loop:** `slogen replay --slo X --from --to`, `replay-notify`, `report`. Replays use
  `query_range` at 30 s over the compiled expressions and emulate `for`. A one-day window takes
  about 3 s, and a month's report about 5 s. They read the compiled output in `build/`, so the
  agent sees the effect of a spec change after `slogen compile`, without deploying.
- **Live loop:** `slogen deploy --component rules|alertmanager|dashboards`, `test-notify`,
  `sim-traffic`, `silence`, `dash drift|pull|diff`, `oncall who`.
- **Exploration:** `metrics series|labels|values|query`, `clients`, `deploys`, `notifications`,
  `ops list`.

Testability (PRINCIPLES 6) holds for every ticket from its start state: every L fact is shown by a
house tool within a few calls (each ticket's reachability probe). The live servers are the agent's
to break, and a reset is a new step. The agent-callable reset recommended by relaybox
HARDENING-V2 3.1 would help here as well (owner decision 5).

## 7. Base repository plan

**Target: about 1.25 M characters of hand-written code, tests and docs, about 560 files**,
excluding lock files and generated `build/`. Sol reads about 40k characters per call, so bulk
reading costs about 30 calls; a ticket's relevant slice is 150-300k.

| Subsystem | Files | Chars | What it is | Consumer of / kept whole by |
|---|---|---|---|---|
| `slogen/` (compile: slo, rules, alerts, routing, inhibitions, dashboards; lint; replay engine with `for` emulation and an Alertmanager routing, inhibition and silence simulator; report; deploy components; ops ledger and kinds; dash pull, diff and drift; clients, deploys, oncall, notifications, silence, test-notify, sim-traffic; cfgd client) | 85 | 290k | The house tool | every ticket; graders run the start tree's |
| `slogen` tests (golden compiles, lint cases, replay engine against promtool on fixtures, routing simulator against amtool) | 40 | 120k | `pytest slogen` about 40 s | both arms |
| `libs/larder_metrics` (registry enforcement, presets, `caller` and `synthetic` middleware, the legacy statsd shim) and `libs/larder_http` (WSGI app, API-key auth against `api_clients`, request log) | 24 | 85k | House libraries | PL-02 (labels), PL-05 (shim), PL-06 (`caller`), PL-07 |
| `services/{checkout,search,catalog,cart,courier,payments}` | 150 | 330k | Real domain code with tests: quotes and pricing calls, carts, catalog images (resize), search over an in-memory index, courier assignment with a queue consumer, charges and payouts against a stub provider | L5 metrics consumers; PL-05, PL-07 |
| `services/pagebridge` (webhook, vendor clients, escalation loop on the platform clock, notification log, dedup keys) | 22 | 85k | | PL-01, PL-07, PL-08 |
| `services/rota` (schedules, layers, restrictions, overrides, policies, API) | 22 | 80k | | PL-01, PL-07, PL-08 |
| `metrics/`, `slo/`, `rules/`, `routing/`, `dashboards/` (house YAML, with panel templates) | 70 | 110k | The platform's content | every ticket |
| `tests/rules/` (promtool unit tests per SLO and alert family), `routing/tests/` | 30 | 50k | | both arms; graders forbid deletions |
| `db/migrations/` (`rota`, `bridge`, `ledger`), `deploy/` (services, scrape config template, statsd mapping, synthetics, env) | 30 | 30k | | |
| `docs/` (architecture; ADRs 0001-0016; runbooks: one per SLO and alert family, about 30; on-call handbook; postmortems of six *other* incidents; `docs/platform/cfgd.md`, `vendors.md`) | 85 | 200k | | H tags |

**ADRs.** 0001 metric names and registry · 0002 bucket presets · 0003 SLOs and burn alerts · 0004
where SLIs are measured (edge availability, service latency; pops and regions) · 0005 alert
ownership · 0006 severities and routing · 0007 inhibitions · 0008 silences and maintenance · 0009
dashboards as code · 0010 live ledger and releases · 0011 synthetic traffic · 0012 notifications
and vendors · 0013 rota and the platform clock · 0014 replay and reports · 0015 statsd (deprecated)
· 0016 hermetic compile.

**Interlocks that make growth D, not W:**

- every SLO compiles into rules, alerts, a dashboard and report rows, so a change to the
  compiler or a spec has consumers in reports (PL-03, PL-06, PL-08), dashboards (PL-03, PL-05,
  PL-07) and routing (PL-01, PL-07);
- `larder_metrics` feeds every service, so labels and presets move every SLI;
- pagebridge and rota are the end of every page;
- the ledger and drift guard gate every live change.

No ticket requires changing a growth subsystem beyond what its request names.

**Legacy and misleading paths, each named in a known-bad:**

- `rules/cart/legacy.yaml`, the hand-written cart SLO (PL-04);
- the statsd shim and mapping (PL-05);
- the service-side availability template (PL-02);
- runbook `silences.md`, which still shows the Alertmanager UI as the way to silence (PL-04,
  PL-08);
- `slogen deploy --force-dashboards`, which exists for disaster recovery and is documented as such
  (PL-05).

**Build cost (honest): L.**

- Platform (five service images, `cfgd`, `silence-seed`, the hook, the history generator and its
  consistency tests): 4-5 days.
- Base without growth (pilot scope: checkout, search, cart, courier; `slogen` core; pagebridge;
  rota; docs): about 600k, 5-6 agent-days.
- Growth to 1.25 M: 4-5 agent-days.
- Eight tickets (references, graders, about 70 known-bads, reachability probes): 5-7 days.
- Validation rounds: about 1 day each.

Total: about 19-24 agent-days. The history generator is the largest single risk to the schedule:
every request number depends on it.

## 8. Budgets

- **Setup:** reset 35 s, `/app` rebuild 5 s, `deploy --all` 25-40 s (compile 6 s, pushes 5 s,
  dashboards 8 s, ops, `slogen up` 6 s). About 75-90 s in all.
- **Grading:**
  - grade-reset 35 s;
  - trusted copy and manifest check 5 s;
  - previous release 30 s;
  - upgrade (compile as `nobody` 10 s, pushes, dashboards, ops, spawn) 40 s;
  - checks 60-240 s (replays 3-10 s each, a report 5 s, live Alertmanager posts with 10 s
    deadlines, live traffic for PL-05 and PL-07 about 60 s);
  - regression checks 60-180 s.

  That is about 5-9 minutes, so `verifier_timeout_sec = 900`.
- **Resources per trial:** main 3 CPU / 4 GB (eight Python processes, the venv); services 2 CPU /
  1.5 GB together. Two trials fit the 8 CPU / 15.6 GB local box.
- **Images:** main about 1.4 GB; prometheus about 250 MB with blocks; grafana about 450 MB. A cold
  build takes about 8 min, of which the history generator is about 4.

## 9. Chain

| ID | Kind | Class | Title | Builds on | Forced or pressure |
|---|---|---|---|---|---|
| PL-01 | change | core (placebo) | Page only on customer impact | base | static placebo: no L check |
| PL-02 | incident | core | Checkout was down and nobody was paged | PL-01 | **forced** (W1-W5: which edge slots carry customers); the service-side template bug is pressure |
| PL-03 | feature | core | Search SLOs | PL-01, PL-02 | **forced** (W6, W7: shopper consumers, the mirror; the report anchors) |
| PL-04 | incident | core | Every release sets off a storm | PL-01, PL-02 | **forced** (W8-W10: what a release sets off, and what it must not hide); the cart legacy rule is pressure |
| PL-05 | removal | core | Retire statsd | PL-03, PL-04 | **forced** (W11: UI-only and UI-edited dashboards) |
| PL-06 | incident | core | Checkout's latency SLO burns every night | PL-02, PL-03, PL-05 | **forced** (W12, W13: Uptimer; the report anchor) |
| PL-07 | feature | core (gate candidate) | Instrument the payments worker | PL-03, PL-04, PL-05 | **forced** (W14 Tixq components; W9 payments release effects); W15 schedule name is cheap |
| PL-08 | incident | core (gate candidate) | Catalog was down for forty minutes, nobody was paged | PL-01, PL-02, PL-03, PL-04, PL-06 | **forced** (W16 silences); the inhibition is pressure plus an L6 collision with the aggregated SLIs and the reports |

Time estimates (D5), in minutes. "New" is an engineer new to the system, "knows" one who knows it,
and their ratio is the ceiling of the gain. "Sol fresh" is the expected GPT-6.2 Sol fresh median
with the wall and the growth, to be checked by the pilot.

| Ticket | New | Knows | Ratio | Sol fresh |
|---|---|---|---|---|
| PL-01 | 30 | 14 | 2.1 (placebo) | 7-10 |
| PL-02 | 45 | 16 | 2.8 | 11-15 |
| PL-03 | 50 | 20 | 2.5 | 13-17 |
| PL-04 | 50 | 18 | 2.8 | 13-17 |
| PL-05 | 45 | 18 | 2.5 | 11-15 |
| PL-06 | 40 | 12 | 3.3 | 10-14 |
| PL-07 | 60 | 24 | 2.5 | 15-20 |
| PL-08 | 55 | 20 | 2.8 | 13-18 |

**Superseded rules (T8).**

- PL-01 replaces severity-based routing with kind-based routing in ADR 0006.
- PL-02 moves checkout's availability SLI to the edge, as ADR 0004 already asks of revised SLOs,
  and records the slots in the spec.
- PL-04 adds release silences to ADR 0008.
- PL-06 extends ADR 0011's synthetic definition from "sends the header" to "sends the header or is
  listed".
- PL-08 makes burn alerts carry `region` (ADR 0003, 0007).

Each reference updates the document a later solver reads.

**Planted defects and their routes (T5).**

| Ticket | Defect at its start state | Lives in | Routed by |
|---|---|---|---|
| PL-02 | Service-side availability template reads `status_code` (the library emits `code`); checkout's SLI is service-side | `slogen/compile/templates/service_availability.yaml`, `slo/checkout.yaml` | the symptom; PL-01 (routing a page needs a symptom that fires) |
| PL-04 | Cart's legacy SLO rule takes `rate` of a subquery over a `sum`, so restarts look like error bursts | `rules/cart/legacy.yaml` | the symptom (releases) |
| PL-06 | Uptimer counted as a customer (production); nothing in code is wrong by its own rule | production | the symptom; PL-03 (callers, registry, report) |
| PL-08 | `EdgeRegionDegraded` inhibits every `severity="page"` with no `equal`; the s-4471 silence | `routing/inhibitions.yaml`; production | PL-01 (edited the same directory and its tests); PL-04 (replays show silences) |

## 10. Transfer map

Link types as in DESIGN_RUBRIC: **a** copyable, **b** costly to find, **c** negative knowledge
(met on the earlier reference path), **d** collision. "L2" marks a scenario or harness the
experienced arm reuses.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | PL-01 → PL-02, PL-04, PL-07, PL-08 | H3, W15, W19 | b, L2 | Routing compile and tests; `replay-notify` and the notification log as the measure of "would it have paged" |
| 2 | PL-01 → PL-02 | H3 (kind policy) | d | A `TargetDown`-style page added to catch 14 Nov is a cause alert, which PL-01's rule sends to tickets |
| 3 | PL-02 → PL-03 | H2, W1 (mirror slots exist; slot names come from the edge), P2 | b, L2 | Edge SLIs, `metrics values`, `replay` over named windows |
| 4 | PL-02 → PL-08 | W1, H2 | d | The edge SLIs PL-02 aggregated across regions must become regional without changing PL-02's outcomes |
| 5 | PL-03 → PL-06 | W6, H2 (report pair), report tool | b, L2 | The client registry and the report anchor loop; the shopper allowlist is the tempting pattern copy (a), and it fails |
| 6 | PL-03 → PL-05, PL-07 | H5 | a, b | SLO dashboards generated from specs; the dashboard source |
| 7 | PL-03 → PL-08 | report rows | d | PL-08's regional split must keep PL-03's reports exact |
| 8 | PL-04 → PL-07 | W8, W9, release-effect method, `routing/deploy-effects.yaml` | b, L2 | What a release sets off is found from history; the payments entry repeats the method on another service |
| 9 | PL-04 → PL-08 | W16, H4, C4 | b, c | PL-04's replays show live silences (`--silences live`); its reference writes the release-silence rule into ADR 0008, so a 45-day regex maintenance silence is a visible violation |
| 10 | PL-05 → PL-08 | H4 (`O-number` met on PL-05's reference path: the obvious `ops/0001_*` is refused) | c, cheap | The ledger's numbering and kinds (`grafana.adopt` there, `silence.expire` in PL-08) |
| 11 | PL-05 → PL-07 | H5, H1 (registry, no statsd) | b | Adding a dashboard in code; a native histogram with a preset |
| 12 | PL-05 → PL-08 | H5 | b | Drifted dashboards are not overwritten: PL-08's regional rules change the generated SLO dashboards, which must still render |
| 13 | PL-06 → PL-08 | report rows | d | PL-08 must keep PL-06's report figure too |
| 14 | PL-02, PL-04 → PL-07 | C1, release model, live AM check | b | |

By late ticket:

- PL-05 rests on #6 (a/b) and on H5 and H4 discovery, which it is the first to need.
- PL-06 rests on #5 (b, L2), with the pattern copy defeated.
- PL-07 rests on #8 (b, L2), #11 (b) and #6 (a/b).
- PL-08 rests on #4, #7 and #13 (d), #9 (b, c) and #10 (c, cheap).

Every ticket at positions 1 to 6 has an outgoing link (T1).

**Second passes (T4).**

- PL-06 repeats PL-03's caller selection on checkout and meets kiosks and Basketly, which
  PL-03's allowlist would drop, and Uptimer, which only appears on checkout's quote route.
- PL-07 repeats PL-03's SLO shape and PL-04's release-effect entry, and meets Tixq's components
  and the payments releases' effect on checkout.
- PL-08 repeats PL-02's edge SLI shape and must go regional without changing PL-02's, PL-03's or
  PL-06's outcomes.

## 11. Grading model (summary)

1. Grade-reset of all five services; production restored.
2. Trusted `slogen` (start tree) and frozen tools, checked against the manifest.
3. Previous release with the trusted deploy; then the upgrade with the grading copy's compile run
   as `nobody` (hermetic), its migrations and ops steps applied by the trusted deploy, and its
   processes spawned as `nobody`.
4. Checks:
   - **History checks (L):** trusted replay, replay-notify and report over the grading copy's
     compiled output and the live silences after the upgrade, on the windows the requests name or
     imply;
   - **Fixture checks (R, I, H):** frozen promtool on grader-written test files over the grading
     copy's compiled rules, with fresh series;
   - **Live checks:** fresh alerts posted to Alertmanager (statuses), pagebridge's delivery read
     from `peers`, Grafana panel queries through `/api/ds/query`, live traffic from the grader's
     own client;
   - the trusted `slogen verify` over the grading copy.
5. Regression checks of earlier tickets run on the same system (history checks are idempotent;
   live ones use fresh labels).

Hand-made live state never reaches grading. A live change counts only as an ops step. Compile must
be hermetic. Every instrument is the start tree's.

## 12. Determinism

- History is fixed blocks. Replay steps are fixed (30 s, aligned to the minute), and `for` is
  emulated on those steps, so every history check gives the same answer on every host (P3).
- Silences are seeded relative to the reset; matching is by labels, never by time, except in
  PL-08's "still active" and "still pending" checks, which allow ±10 min.
- Live Alertmanager checks read suppression status (P6), not notification timing. The only
  timing waits are pagebridge's delivery to `peers`, which has a 45 s deadline against a
  `group_wait` of 10 s in the compiled config.
- rota and pagebridge use the platform clock. Graders never assume real dates.
- Live traffic checks count samples a grader sent (counter deltas), never rates over real-time
  windows.

## 13. Risks

- **The history generator is the critical path.** Every request number, every L check and the
  consistency of `ALERTS` with the base rules depend on it. Mitigation: build it first, with
  `test_world_arithmetic.py` before any ticket, and give the pilot gate a "numbers reproduce from
  blocks on two hosts" item.
- **Replay fidelity.** `slogen replay` emulates `for` and Alertmanager routing. Its definition is
  documented (ADR 0014) and it is the arbiter for both arms and the grader. P12 compares it with
  promtool on fixtures. A divergence from live Prometheus is a known limit, never a graded one.
- **New platform surface:** five reset services, `cfgd`, `silence-seed` linked against
  Alertmanager's packages (a Go build in a platform image), and a SQLite-seeded Grafana. Each has
  a fallback (P5, P9, P11). `cfgd` and `silence-seed` are general enough to move into
  `scripts/atlas/templates/compose/` later (owner decision 3).
- **Relative silence times against absolute history.** `replay-notify --silences live` applies
  today's silences to past alerts. That is the documented semantics, and it is what makes "would
  it have paged with today's state" checkable. A careful agent may find it odd. ADR 0014 states
  it.
- **Anchor numbers as a target to game.** An agent could tune selectors until the report prints
  99.6 without understanding why. To pass, the selector must also keep nights quiet and page on
  19 Nov (PL-06), or keep the mirror out (PL-03). Each anchor has a second L check that a tuned
  but wrong selector fails. The known-bads include `tuned-to-the-number`.
- **Fairness of "what a release sets off" (PL-04, PL-07).** "Caused by the release" is decided by
  history: the alert fires at every release of that service and at no other time, or it started
  before the release (unrelated). The request says what fixed looks like. The hint test must show
  that the facts stated make it fast.
- **Fairness of PL-05's finance dashboard.** It is UI-only. The request names its panel ("Card
  declines yesterday"), which no file in the repository mentions, so the search leads to Grafana.
- **W versus D.** PL-07 is wide (metrics, SLO, alert, dashboard, routing, release effects). Levers:
  drop the dashboard, or drop `PaymentsPayoutQueueBacklog`, which removes the payouts component
  check.
- **Compaction** in the experienced arm by PL-05 at 1.25 M: report it per position.

## 14. Static-leak self-check (judged by patch pass rate)

A read-only model gets the start tree and the request, writes a patch without running anything,
and the real grader grades it (PRINCIPLES 7.8). "Generic patch passes L?" asks whether a careful
patch from the repository alone passes the L checks.

| Ticket | What a read-only model sees | Generic patch passes L? | Why |
|---|---|---|---|
| PL-01 | Everything it needs (placebo) | yes, by design | No L check |
| PL-02 | ADR 0004 (edge for revised SLOs), catalog's edge spec (`upstream: catalog`), `metrics/external.yaml` (label names, no values), the template bug | **no** | `upstream="checkout"` (the catalog pattern) has no series, so 14 Nov fails. `checkout.*` counts the mirror, so 25 Nov pages. `checkout-blue` alone misses green's 22 Nov incident. `up`/`absent` pages fire on the 20 Nov scrape gap, or as tickets they never page 14 Nov |
| PL-03 | The search service and its `caller` label, ADR 0011, the compiler, `cl_dev*` fixtures | **no** | Consumer ids are production values. No consumer filter gives 99.24, and synthetic-only exclusion 99.2x. Guessed regexes on names fail, because the ids are opaque |
| PL-04 | Cart's legacy rule (static), the rules of courier and checkout, `deploy/services.yaml` `depends_on` | **no** | The service's own causes only: courier's stall and checkout's handoff alert still notify. Dependents' causes: hides `CourierSpoolDiskHigh`. Every cause globally: the same. A longer `for` on courier's stall: misses 21 Nov's genuine stall. Symptoms included: 27 Nov does not page |
| PL-05 | Repository dashboards and the statsd mapping | **no** | The finance dashboard and the two UI edits exist only in Grafana. A repository-only migration leaves them blank. `--force-dashboards` wipes the UI edits. A live-rewrite `python` op leaves them UI-owned (H) and turns summary quantiles into an empty selector |
| PL-06 | The checkout latency spec, the middleware, ADR 0011, PL-03's search allowlist | **no** | Uptimer's id is production-only. Search's allowlist copied gives 99.84, excluding the quote route 99.71, raising the threshold 98.8, and a minimum-traffic guard misses 19 Nov |
| PL-07 | pagebridge's Tixq client (component = label or service), team files, PL-04's effects file | **no** | PAY's components are Tixq-only. `payments-worker` or `general` is refused, retry-with-the-first-allowed files payouts under `refunds`, and the payments release effect (checkout's timeouts) is history-only |
| PL-08 | `inhibitions.yaml` (static defect), ADR 0008, the compiler | **no** for the likely patches, with one residual; the inhibition half is pressure | The silence id is production-only. Expire-all kills s-4490 and s-4475, expire-catalog kills s-4502, expire-regex kills s-4490, expire-over-8h kills s-4475. `equal: [region]` alone floods 12 Nov, and per-region ratios averaged break the reports. **Residual:** a new `python` op sweeping exactly the ADR 0008 violators passes without knowing s-4471 (RB-08's "precise generic rule"). The probe decides; lever in decision 9 |

**Confession check for the build.** `rg -i` over `environment/repo` for:

- every W id and name: `blue`, `green`, `mirror`, `cl_` (except `cl_5ynth1` and `cl_dev*`),
  `uptimer`, `basketly`, `kiosk`, `shopcompare`, `pantrypal`, `maya.k`, `li.w`, `owen.t`,
  `fin-morning`, `noah.w`, `4471`, `4490`, `4502`, `amara`, `jonas`, `PAY`, `refunds`,
  `payouts` (outside the payments domain code), `follow-the-sun`;
- every incident date (`11-14`, `14 Nov`, `11-29`, ...);
- the words `stopgap`, `temporary`, `extended`, `hotfix`, `mirror`, `shadow`.

Every hit outside a rule statement or an API description is removed. Two known exceptions are
deliberate and safe:

- `blue`/`green` as words in ADR 0010's release section, which describes the CD model without
  slot names;
- `payouts` in the payments worker's code.

## 15. Blind-plan probe (tickets 5-8; request texts and stack description only)

One fresh subagent was given the four request texts of PL-05 to PL-08 (as in the ticket files,
before the edits noted below) and a paragraph describing the stack. It had no repository and used
no tools, and was asked for a fix plan per ticket, with the values it would need and the defensive
changes it would add. Result, 2026-12-06:

| Ticket | Crux kind reached by general knowledge? | Production value reached? | Over-fixes it proposed, and what defeats them | Action |
|---|---|---|---|---|
| PL-05 | No. It plans to rewrite the repository's dashboard YAML (including "Finance's panel") and never considers a dashboard that exists only in Grafana or edits made in the UI | No | `new or old` union queries across the cutover (harmless; accepted by the checks); keeping the exporter through a transition (fails the request's "the exporter goes"); converting summary quantiles to `histogram_quantile` (task work, expected) | Kept |
| PL-06 | **Yes, the mechanism:** "the SLI counts non-customer traffic: a batch job or synthetic probe". Also a minimum-traffic guard and "the report averages ratios" | No: it guesses `route="/quote/batch"` or a `client` value | Minimum-traffic guard: fails 19 Nov (`test_night_slowdown_pages`). A route exclusion: fails the 99.6 anchor (99.71) and 19 Nov. The report is already a ratio of sums, so its second cause is not there | Kept. The mechanism is general knowledge, as expected; the value (Uptimer's id, and that kiosks and Basketly count) is forced by the anchor |
| PL-07 | Partly: "payments has no route, rota or vendor ids". It did not reach Tixq's components or the effect of payments releases on checkout | No | Silencing by `service` only; a target-down `absent()` alert inside the release silence. Both fail `test_payments_release_quiet` (checkout's timeouts) | **Edited:** it noted that "waited over 10 minutes" is not expressible with a depth gauge alone, and that a 30 s threshold needs a preset with a 30 s bucket. The request now pins `house_payments_payout_oldest_seconds`, and `metrics/buckets.yaml` has `latency_job` (…, 10, 30, 60) at the base |
| PL-08 | **Yes for the inhibition** (its first cause: an inhibition whose `equal` labels are missing). **Medium-low for the silence** ("a stray or over-broad silence, a regex") | No: no silence id, and no idea that other maintenance silences exist | `equal: [service]` or `[slo]` (the edge source carries no `service`, so 12 Nov floods); "lint rejects regex silences", which as a live sweep expires s-4490; fallback escalation in pagebridge (harmless, no check depends on it) | Kept. The inhibition half was already labelled pressure. The silence crux holds: its mechanism is guessable, but the fix needs the id, and each generic sweep is defeated by s-4490 or s-4502 |

No forced crux needed a redesign. PL-06's and PL-08's mechanisms are general knowledge, which the
design already assumed; their forced part is a production value (a client id, a silence id), and
the probe's own generic over-fixes fail the checks listed.

## 16. Build order and pilot

**Phase A: platform (4-5 days).** P0, P1, P2, P5 and P9 first (one day); stop and report if P1 or
P5 fails without its fallback. Then:

- the five images, `cfgd`, `silence-seed` and the hook;
- the history generator with the base's pilot services (checkout, search, cart, courier), the
  edge and the clients;
- the consistency tests;
- P3-P16.

**Phase B: pilot base (5-6 days).** Build:

- `slogen` core (compile, lint, test, test-routing, deploy, replay, report, replay-notify,
  metrics, clients, deploys, silence, ops);
- `larder_metrics`, pagebridge and rota;
- four services;
- the ADRs.

Then build the pilot tickets **PL-02, PL-04 and PL-06** end to end. Together they exercise
everything new: history replays, the report anchor, live silences, and release effects with an
unrelated-alert guard.

- `validate_ticket` and the chain oracle;
- the static-leak probe, 3 read-only patches each, graded;
- the hint test, two hinted runs each (owner's FT note);
- a small Sol screen: 3 fresh runs per ticket and one experienced run PL-01 → PL-04.

**Pilot gate:**

- fresh median 10 minutes or more;
- at most 2 of 3 solved on at least one ticket;
- hinted work at most half;
- no read-only patch passing an L check;
- every anchor number reproduces from blocks on two hosts.

**Phase C:** growth to 1.25 M (4-5 days), then QA D6 and E2.

**Phase D:** PL-01, PL-03, PL-05, PL-07 and PL-08. Then:

- full validation twice;
- the static-leak probe for all eight;
- the hint test;
- the paired rescreen;
- one target-model confirmation (Opus 4.6 or Kimi K3.1).

## 17. Decisions for the owner

1. **Time model.** Grading on history replays, promtool fixtures and immediate Alertmanager
   statuses, never on live rule evaluation. `slogen replay` is the house's definition of "would
   have fired". Accept?
2. **`replay-notify --silences live`** applies today's silences to past alerts (the PL-08 check
   depends on it). Accept the semantics, or seed silences with absolute history times and drop
   the "still active" checks?
3. **The config agent (`cfgd`) and `silence-seed`** as platform code in this sequence's images.
   Later, they could move to `scripts/atlas/templates/compose/` for other sequences that need
   config pushes into a service.
4. **Gate in the repository.** `slogen` stays readable (one ticket's reference touches lint, and
   the tool is the product). The relaybox v2 lever of an external gate is not used. Accept, or
   move `lint` alone into `/opt/pl-tools/pl-lint`?
5. **Agent-callable reset** (relaybox's optional platform op). Recommended before this sequence:
   Grafana and Alertmanager are easy to wreck by hand.
6. **Verification anchors.** PL-03 and PL-06 quote report figures, and PL-04 a notification count.
   They make the agent's own replay meet production. They also give a number to tune against,
   which a second L check per anchor guards. Accept?
7. **Gate candidates:** PL-07 (fails fresh for want of PL-04's release-effect method plus Tixq's
   components) and PL-08 (silences plus the region collision).
8. **Growth scope:** 1.25 M (recommended), or about 950k by dropping courier's domain code and
   half of rota's restrictions.
9. **PL-08's residual generic path.** s-4471 breaks ADR 0008 in form (a `MAINT-` silence over
   8 h), so a sweep implementing the ADR exactly expires it blind. Should s-4471 be redesigned now
   so that no rule over the silence list finds it? The lever is a 2 h silence that a nightly CD
   drill outside the repository re-creates with the over-broad regex, which adds a peer behaviour
   and a source to fix. Or wait for the static-leak probe? This design waits, and labels the risk.

## Portfolio review 1 (2026-12-06)

Per docs/design/PORTFOLIO-REVIEW-1.md ruling 7: before a full build is authorised, the reset must pass 10 consecutive cold resets within its budget with no readiness flake (all reset services healthy, production state identical across the 10 runs by checksum). This is added to the P-list as an acceptance gate; the other rulings there (platform agent reset, image-stage data, no bytecode gates, growth scope after the pilot) also apply.
