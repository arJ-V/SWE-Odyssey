# gridboard

<!-- sequence: gridboard | ticket prefix: GB | tool: boardctl -->

Design for owner review (2026-12-06). Not built. Version 2 rules throughout: PRINCIPLES 6 and 7
(7.8 judged by patch pass rate), HARDENING.md section 7 (including "every forced crux must defeat
the generic over-fix"), BUILD.md ground rules, PLATFORMS.md. Revised for portfolio review 1 (section
21): GB-05 is now forced; there is a 0.9 M one-node first cut; no second new forced crux could be
added honestly.

| | |
|---|---|
| Sequence id | `gridboard` |
| Ticket prefix | `GB` |
| Tool | `boardctl` (an escript outside the repository; `bin/boardctl` is a three-line shim) |
| Platform | `compose`. First Elixir/BEAM sequence. Platform requirements are listed under "The platform" below. |
| Services (reset every step) | `db`: Postgres 16.4 (alpine). Data is on tmpfs; `pg_stat_statements` is preloaded; production is restored from a template database at every initdb. |
| App processes | Two clustered BEAM nodes, `gb1` and `gb2`, run in main from the repository. Graders spawn both. |
| Language | Elixir 1.17.3 on Erlang/OTP 27.1.2. Phoenix 1.7, LiveView 1.0 and Ecto 3.12, with HEEx templates, a small amount of JavaScript (LiveView hooks), and SQL. |
| Time budget | 1800 s per ticket; verifier 1200 s |

## 1. The system

gridboard is a real-time team task board. Organisations have boards; boards have columns and
cards. People drag cards between columns, edit them in place and see each other's changes and
faces live. Column rules ("automations") react to cards entering columns. Custom fields hold
per-board data. Wallboards (TV kiosk devices) show boards in warehouses and lobbies:

- newer firmware renders a board as a LiveView and rotates through a playlist;
- older firmware polls a JSON API.

Board access comes from direct membership, from org admin rights, or from groups in a company
directory that IT maintains in the same Postgres. Production runs two nodes behind a non-sticky
balancer. They share Phoenix.PubSub (`:pg`) and Phoenix.Presence, and a per-board leader process
coordinates rank maintenance across the cluster.

The chain:

1. fixes cards that jump back after column rules run;
2. adds bulk moves;
3. recovers a board that crashes on a custom-field shape only production has;
4. adds inline editing with a "who's editing" indicator across both nodes;
5. fixes subscriptions and presence that leak as pages and wallboards switch boards, and wallboard
   sessions that one firmware leaves open;
6. retires the v1 polling API while keeping the 23 wallboards that still depend on it;
7. moves long boards to streams;
8. ends with an offboarded contractor who keeps seeing a board, because IT's offboarding reaches
   the database without reaching the app.

The late tickets cash in what earlier ones taught about this system:

- versioned writes and the change feed;
- event consumers;
- presence keys and metas;
- the subscription bookkeeping hook;
- the directory and IT's objects in it;
- the production map (orgs, devices, the access log);
- the scenario harness `boardctl drive`.

### Stack and pins

| Item | Pin | Note |
|---|---|---|
| Base image | `hexpm/elixir:1.17.3-erlang-27.1.2-debian-bookworm-20241016`, by digest | Elixir and OTP in `/usr/local` |
| Phoenix | 1.7.14 | No Tailwind; plain CSS, esbuild only |
| phoenix_live_view | 1.0.x (exact patch in `mix.lock`, recorded in P1) | Streams, `phx-viewport-bottom`, JS client in `deps/` |
| phoenix_pubsub | 2.1.3 | `:pg` adapter across nodes |
| ecto_sql / postgrex | 3.12.x / 0.19.x | `Postgrex.Notifications` for LISTEN |
| bandit | 1.6.x | HTTP server |
| jason, telemetry, plug_crypto, pbkdf2_elixir | lock | No NIF deps, so nothing compiles C at run time |
| esbuild | hex 0.8.x; binary 0.23.x baked into the image | `config :esbuild, path:` points at the baked binary |
| Postgres | `postgres:16.4-alpine`, by digest | `-c shared_preload_libraries=pg_stat_statements` |
| Chromium | Playwright 1.65.2 headless shell (platform layer) | Browser checks in GB-07 only |
| Grader runtime | OTP 27.1.2 + Elixir 1.17.3 copy on a read-only volume `/opt/gridboard-grader` | Runs the frozen `boardctl`; P13 |

`mix.lock` is the dependency pin. Deps are never vendored into the repository, so they don't
count toward its size or its grep noise. They are baked into the image (section 4.3).

## 2. Components at the base

| Component | What it is | Role |
|---|---|---|
| `db` | Postgres 16.4. Database `gridboard`, restored from template `gridboard_production`. Schemas: `public` (app, owned by `builder`), `platform` (clock, stats reset; NOLOGIN owner), `directory` and `it_ops` (owned by NOLOGIN role `it_ops`; builder has SELECT only) | All state |
| `gb1`, `gb2` | `elixir --name gbN@127.0.0.N -S mix phx.server`, `MIX_ENV=prod`. HTTP on `127.0.0.1:4001` / `:4002`; distribution on `127.0.0.1:9100` / `127.0.0.2:9100` with `ERL_DIST_PORT`, no epmd (P4) | Web, LiveView, API, jobs, automations, leaders |
| `Gridboard.Cluster` | Connects to `GRIDBOARD_NODES` at boot and on `nodedown` (real-time liveness) | Cluster |
| `Gridboard.Boards.Leader` | One per board cluster-wide. It is elected by a session-level advisory lock `pg_try_advisory_lock(4242, board_id)` held on the node's single `LockKeeper` connection (`application_name` `gridboard-gbN-locks`). It rebalances ranks and caches WIP counts. It starts on the first subscriber on its node and stops one platform minute after its last local subscriber leaves | Coordination. Its locks are visible in `pg_locks`, a trusted grader observation (GB-05) |
| `Gridboard.Jobs` | Postgres job queue (`jobs` table). One worker per node polls every 500 ms of real time and can be paused (`boardctl jobs pause\|resume`) | Automations, digests, scheduled exports, reindexing |
| `Gridboard.Clock` | `platform.sim_clock`; nodes LISTEN `gridboard_clock` and re-read the table on each NOTIFY (never trusting the payload) | Business time |

**Web surface:**

- LiveViews:
  - `BoardLive.Show` (columns, card faces, faces of viewers, filters, drawer via `live_render`);
  - `CardDrawerLive`;
  - `BoardListLive`;
  - `OrgLive.Members`, `OrgLive.Groups`, `OrgLive.Settings`;
  - `ActivityLive`, `SearchLive`, `MyWorkLive`;
  - `AutomationLive` (rule editor), `FieldsLive` (field editor), `ImportLive`;
  - `KioskLive` (firmware 3.1+ wallboards): rotation by `push_patch` to `/kiosk?slide=N`, or one
    board pinned with `?board=ID`. It writes one `kiosk_sessions` row per session, and a per-node
    `Kiosks.SessionMonitor` closes the row when the process ends (and closes rows left open at
    boot, `close_reason = 'node_restart'`).
- JSON API:
  - v1 (legacy, polling: `/api/v1/boards/:id/cards`, `/changes?since=`, `/cards.csv`, `/activity`; user, integration and device tokens; exempt from H1);
  - v2 (scoped tokens, through contexts: `/api/v2/boards/:id/cards`, `/cards/:id`, `PATCH /cards/:id`, `/search`).
- Admin endpoint `/_ops/top`, guarded by the ops token. It shows per-node LiveView, subscription and presence counts. It is agent code, used by `boardctl top` as an aid, never by graders.

**Tables (`public`):**

- People and orgs: `orgs`, `users` (`directory_id`), `user_tokens`, `api_tokens` (`kind` user, integration or device; `token_hash`), `memberships`, `board_members`, `board_group_grants` (`board_id`, `directory_group_id`).
- Boards and cards: `boards` (`seq`), `columns` (`wip_limit`, `wip_mode` soft or hard), `cards` (`version`, `rank` with `COLLATE "C"`, `column_id`, `archived_at`, `field_values` jsonb), `labels`, `card_labels`, `checklists`, `comments`, `watchers`, `custom_fields` (`type` text), `saved_views`.
- Events and history: `change_feed` (`board_id`, `seq`, `card_id`, `kind`, `version`), `activity`.
- Rules and work: `automation_rules`, `jobs`, `notifications`, `search_documents`.
- Integrations and devices: `mirror_links`, `scheduled_exports`, `kiosk_devices` (`firmware`, `kind`, `playlist`, `rotate_seconds`), `kiosk_sessions` (`device_id`, `node`, `board_id`, `user_agent`, `url_params` jsonb, `opened_at`, `closed_at`, `close_reason`), `announcements`.
- Operations: `api_request_log`, `ops_applied`, `ops_audit`, `schema_migrations`.

`directory` (IT): `people` (`id psn_*`, `email`, `name`, `status`), `groups` (`id grp_*`, `name`),
`group_members`. `it_ops` (IT): functions `offboard_user`, `set_group_members`, `rename_person`,
and their `sandbox_*` variants for `@devco.example` people (EXECUTE granted to the builder);
tables `offboard_log`, `change_log`.

## 3. House mechanisms and conventions

Every rule has a gate in `boardctl verify`. The gate parses the tree's `lib/`, `priv/` and `config/`
with `Code.string_to_quoted/2` and reads the registries as data; it never compiles or evaluates
the tree (section 4.4). Each finding is one line, `FAIL <rule>  <file:line>: <what>`, followed by
`verify: N rule(s), M finding(s)` and exit 1. A finding names the rule and the place, never the
fix. `boardctl rules [RULE]` prints each rule's text.

- **H1 Contexts own data.**
  - `Gridboard.Repo`, `Ecto.Query` and `Ecto.Multi` appear only in modules under a context root
    listed in `lib/gridboard/boundaries.exs`.
  - The web layer calls context functions.
  - Exemptions live in `boundaries.exs` (`exempt:`); graders accept them only shrinking.
  - At the base, `GridboardWeb.Api.V1.*` is exempt.
  - ADR 0001.

  ```
  FAIL H1-boundary  lib/gridboard_web/live/board_live/show.ex:212: Repo.all outside a context
  ```
- **H2 Topics and subscriptions.**
  - Topic names come only from `Gridboard.Topics` (`board/1`, `board_presence/1`, `card/1`,
    `user/1`, `device/1`, `org_announcements/1`).
  - `Topics.subscribe(scope, topic)` authorises through the topic family's authoriser.
  - LiveViews subscribe only through `GridboardWeb.Live.Subscriptions` (an on_mount hook with
    named slots: `put(socket, slot, topic)`, `drop(socket, slot)`).
  - ADR 0002: a page holds subscriptions only for what it shows, and leaving a board drops them.

  ```
  FAIL H2-topic  lib/gridboard/automations/runner.ex:88: Phoenix.PubSub.broadcast outside Gridboard.Topics
  FAIL H2-subscribe  lib/gridboard_web/live/kiosk_live.ex:61: Topics.subscribe in a LiveView outside Live.Subscriptions
  ```
- **H3 Versioned writes and the change feed.**
  - Writes to `Card`, `Column` and `Board` (insert, update, delete, `*_all`) happen only inside
    `Gridboard.Versioned`.
  - `Versioned` applies `optimistic_lock(:version)`, takes the board's `seq` (row lock), writes one
    `change_feed` row per card changed and collects events for after commit.
  - A write carrying an expected version that no longer matches returns `{:error, :stale}`.
  - Pages apply a card event only when its version is newer than what they show.
  - ADR 0003.

  ```
  FAIL H3-versioned  lib/gridboard/boards/cards.ex:301: Repo.update_all on Gridboard.Boards.Card outside Gridboard.Versioned
  ```
- **H4 Events and consumers.**
  - Every event kind is registered in `priv/events/kinds.exs` with its consumers (`Activity`,
    `Search.Indexer`, `Notifications`, `Integrations.Mirror`, `Automations.Trigger`).
  - Each listed consumer has a `handle_event/2` clause for the kind, or lists it under `ignore:`.
  - `Events.publish/1` runs only after commit, never inside `Repo.transaction`.
  - ADR 0004.

  ```
  FAIL H4-event-kind  lib/gridboard/boards/bulk.ex:77: Events.publish of kind "cards.bulk_moved", not in priv/events/kinds.exs
  FAIL H4-consumer  priv/events/kinds.exs#cards.bulk_moved: consumer Gridboard.Integrations.Mirror has no handle_event clause for it
  FAIL H4-publish-in-tx  lib/gridboard/boards/cards.ex:144: Events.publish inside Repo.transaction
  ```
- **H5 Scopes.** Public functions of context modules take `%Gridboard.Scope{}` first, except those
  listed as `system:` in `boundaries.exs`. ADR 0005.
  ```
  FAIL H5-scope  lib/gridboard/boards.ex:96: public def bulk_move/3 does not take a Scope first
  ```
- **H6 Presence.**
  - `GridboardWeb.Presence.track/update/untrack` is called only from `Gridboard.Boards.Presence`.
  - Keys are `"user:<id>"` and `"device:<id>"`.
  - Metas are declared in `Boards.Presence.@meta_keys` (`node`, `joined_at`, `kind`, at the base).
  - A page process tracks itself once per board it shows; ops observers (`hidden: true`) are never
    tracked.
  - ADR 0006.

  ```
  FAIL H6-presence  lib/gridboard_web/live/kiosk_live.ex:40: Presence.track outside Gridboard.Boards.Presence
  FAIL H6-meta  lib/gridboard/boards/presence.ex:58: meta key :editing not declared in @meta_keys
  ```

### Conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Business time (due dates, digests, rule delays, presence idle, leader idle, scheduled exports) comes only from `Gridboard.Clock.now/0`. Liveness (cluster reconnect, job polling, LiveView heartbeats, rotation timers) uses `Gridboard.Clock.real/0`. No `now()` in SQL fragments. ADR 0007 | `FAIL C1-clock  lib/gridboard/boards/editing.ex:31: DateTime.utc_now outside Gridboard.Clock` |
| C2 | **Ops ledger.** A migration changes schema only. A repair of rows is an ops step, `priv/ops/NNNN_<name>.ex`, implementing `Gridboard.Ops.Step`, applied once and in order by `boardctl deploy --component ops`, and recorded in `ops_applied`. Steps applied everywhere are pruned from the tree. Their numbers are never reused, `boardctl ops list` shows the full ledger, and deploy refuses a step numbered at or below the highest applied. ADR 0008 | `FAIL C2-ops  priv/repo/migrations/20261206_x.exs: rows written in a migration`; `deploy: ops step 0031_x: number 0031 already used by applied step 0031_rank_compaction (see boardctl ops list)` |
| C3 | **Releases are upgrades.** A migration applies to production and to an empty database. `boardctl deploy --rehearse` upgrades a fresh copy of production in `gridboard_rehearse`; `--rehearse --empty` builds one from migrations alone. Objects only production has are reached conditionally. ADR 0008, runbook `releases.md` | Grading model (upgrade from the previous release) |
| C4 | **DOM contract.** Card faces are `article[data-test=card][data-card-id][data-version][data-column-id]`; columns are `section[data-test=column][data-column-id]`; faces are `ul[data-test=faces] li[data-key]`; flashes are `[data-test=flash]`; wallboard notices are `[data-test=toast]`. The Sortable hook sends `move` with `{card_id, to_column_id, before_card_id}`. ADR 0006 appendix and `docs/guides/dom-contract.md` | LiveViewTest suite; graders' wire client reads these |
| C5 | Ranks are base-62 fractional keys (`Gridboard.Rank`), compared bytewise (`COLLATE "C"`). The leader rebalances a column when a key exceeds 24 characters | run time |
| C6 | No new dependencies: the build is offline (`HEX_OFFLINE=1`). `mix.lock` must equal the start | `FAIL C6-deps  mix.lock: differs from the locked set` |
| C7 | Pages do not poll the database on a timer. Changes reach pages as events (ADR 0002, 2025 postmortem `docs/postmortems/2025-05-board-polling.md`) | review; GB-08's request repeats it |

## 4. The platform

### 4.1 Services, identities, reset

- **`db`** is the only reset service. initdb (`environment/platform/initdb/`, mounted read-only)
  runs these files:
  - `00-roles.sql`:
    - `builder` (CREATEDB);
    - `verifier`: not a superuser; `pg_read_all_data`, `pg_read_all_stats`, BYPASSRLS, EXECUTE on
      `platform.clock_advance`, `platform.reset_statement_stats`, `it_ops.*`;
    - `reader`: `pg_read_all_data`, BYPASSRLS;
    - NOLOGIN `platform` and `it_ops`.
  - `10-platform.sql`: the clock, and a statement-stats reset (SECURITY DEFINER, qualified,
    `search_path = pg_catalog, pg_temp`).
  - `30-production.sh` (section 6):
    1. restores the dump into `gridboard_production`;
    2. marks it `datistemplate` and `datallowconn = false`;
    3. recreates `gridboard` from it with `STRATEGY FILE_COPY`.

  `[platform].database_init` is not declared. Scratch databases come from
  `boardctl deploy --rehearse --empty` in the agent's shell and from the graders' own empty
  database (built from the grading copy's migrations as the builder).
- **Credentials hook.** It issues the builder (`PG*` for `gridboard`) into `/shared/agent/` and the
  verifier for `test.sh`. There is no NATS, Redis or other service.
- **Main.**
  - Toolchain and baked deps (4.3).
  - The grader venv `/opt/atlas-grader`, with psycopg and Playwright.
  - The read-only volume `gridboard-grader` at `/opt/gridboard-grader`. It holds OTP and Elixir
    for graders, the frozen `boardctl`, the frozen peer simulators and a sha256 manifest.
  - `shm_size: 1gb` and `seccomp-browser.json` (browser checks).
  - Grader accounts `boardgrader` (uid 2301; trusted tools, builds the grader's tools) and
    `boardbrowser` (2302; Chromium).

### 4.2 Production behind the wall

Production history lives in the snapshot, built outside `environment/repo` by
`environment/platform/production/build.py` (section 6), and restored at every reset. The
repository ships schema (migrations), reference seeds (`priv/repo/seeds/reference.exs`: plans,
event kinds mirror, field type catalogue) and a development fixture (`priv/repo/seeds/dev.exs`,
loaded only by `boardctl dev seed`: org `devco`, two boards, a dev wallboard, on ids that never
collide with production). No file in the repository names a production org, board, device,
person, group or ops step, and nothing describes a planted defect. The rules for confession removal
are in section 7.4.

### 4.3 Mix offline deps and build times (BEAM-specific)

- **Baked deps.** At image build, `mix deps.get` runs against `mix.lock` into
  `/opt/gridboard-deps/deps`, root-owned and read-only. `mix deps.compile` runs for `dev`, `test`
  and `prod` into `/opt/gridboard-deps/_build/<env>/lib/<dep>`. Hex and rebar3 are installed into
  `/opt/gridboard-deps/mix_home`, and the esbuild binary into `/opt/gridboard-deps/bin/esbuild`.
- **Configuration.**
  - `mix.exs` sets
    `deps_path: System.get_env("GRIDBOARD_DEPS", "/opt/gridboard-deps/deps")`.
  - `/etc/profile.d/gridboard.sh` sets `HEX_OFFLINE=1`, `MIX_HOME`, `HEX_HOME`, `MIX_ENV=dev` and
    `ERL_AFLAGS="-kernel shell_history disabled"`.
  - Debian's `/etc/profile` resets PATH to include `/usr/local/bin`, where `elixir`, `mix`, `iex`
    and `erl` live, so a login shell finds them. The profile file sets only variables, never PATH.
    The `bin/boardctl` shim calls `/opt/gridboard-tools/bin/boardctl` by absolute path, and the
    escript's shebang names `/usr/local/bin/escript`.
- **The agent's `_build`.** `/app/_build` is gitignored. `boardctl deploy --component deps` seeds
  it from the baked deps' compiled `_build` when missing or stale. Seeding copies only deps'
  directories, never `gridboard`'s own.
- **Staleness (P2).** Setup rebuilds `/app` with the base tarball's original mtimes. If Mix
  decided staleness by mtime alone, a source restored with an older mtime than the manifest could
  keep another step's beam. So `deploy --component build` records a hash of every file under
  `lib/`, `priv/`, `config/` and `mix.exs` in `_build/.gridboard-tree`, and runs
  `mix compile --force` when the hash differs from the last build's. This is the fallback if P2
  fails; if P2 holds, the stamp still guards renames and deletions.
- **Build times (estimates, measured in P3).**
  - Cold compile of the app (about 1.3 M characters, about 430 modules), 4 CPUs: 50-80 s.
  - Incremental compile after editing a context: 3-12 s. Compile-connected dependencies are kept
    low by a house rule: no `import` of contexts in the router and no struct expansion across
    contexts in macros. `mix xref graph --label compile-connected` is clean at the base.
  - `mix test` (about 1,400 tests, LiveViewTest included, async where possible): 70-110 s.
  - `boardctl deploy --all` in setup: 90-130 s (cold compile plus migrations, ops, seed and
    assets). Setup runs before the agent's clock starts.
  - Grading release (cold compile of the grading copy as `nobody` from seeded deps, migrations,
    ops, assets): 110-160 s.
- **No new deps** (C6). An agent that adds a dep fails offline at `deps.get`; the gate also flags
  `mix.lock`.

### 4.4 LiveView testing in the grading path: LiveViewTest versus a browser

- **LiveViewTest is the team's tool, not the grader's.** The repository's suite uses
  `Phoenix.LiveViewTest` (about 300 LiveView tests), and the agent may run it. Graders never run
  ExUnit in the agent's VM: a test compiled into the agent's project runs in the same BEAM as the
  code under test. That code can redefine modules, wrap `ExUnit.Assertions`, replace the formatter
  or write the results file.
- **The graders' instrument is a wire client.** `boardctl drive` is a LiveView client written in
  the frozen escript. It:
  - fetches the page over HTTP;
  - joins `lv:*` over the WebSocket (`vsn=2.0.0`);
  - sends events exactly as the house hooks do (C4);
  - merges diffs as LiveView 1.0's JS client does: statics, dynamics, comprehensions, components,
    and streams with reset, insert, delete and limit;
  - records every rendered state with a monotonic receive index.

  Checks read the C4 DOM contract from the merged HTML. Graders run the frozen copy as
  `boardgrader`, outside every app node. Its fidelity is P8. The agent uses the same tool as its
  scenario harness (L2).
- **The browser is used only where real JavaScript matters:** GB-07's scroll-triggered loading.
  Playwright Chromium runs through `cg.browser()` as `boardbrowser`, on loopback origins
  `127.0.0.1:4001` and `:4002`. Everything else is wire-client checks: they are faster (a join is
  about 50 ms), several users and both nodes fit in one script, and they are deterministic.
- **What the wire client cannot see** is JavaScript-only behaviour of hooks. No graded outcome
  depends on hook internals except GB-07's scroll, which the browser covers.

### 4.5 PubSub and Presence across two nodes

- **Two nodes, deterministic triggers.** Each defect shows only for a specific actor and viewer
  placement (for example, an actor on `gb1` and a viewer on `gb2`), and graders choose the
  placement.
- **PubSub.** Between one sender process and one receiver process, Erlang delivery is FIFO, and
  the `:pg` adapter forwards through one PubSub server per node (P5). Graders therefore use
  **barriers**:
  1. after an action, a marker event published by the same actor's page (a no-op
     `card.touched` from the grader's own session);
  2. wait for the marker on each observer;
  3. then judge what arrived before it.

  Negative checks wait for a barrier and then a quiet window of 1.5 s. Nothing judges timing alone.
- **Presence.**
  - Phoenix.Tracker runs with `broadcast_period: 250` ms, pinned in `config/runtime.exs`.
  - Cross-node joins and leaves converge within 2 × broadcast period + 100 ms on an idle box (P6).
    Positive presence checks wait with a 3 s deadline.
  - A tracked process's exit removes its presence on both nodes within the same bound.
  - Node failure (`down_period` and `permdown_period`) is never part of a check.
- **Leaders.**
  - One leader per board cluster-wide, by advisory lock.
  - A leader stops one platform minute after its last local subscriber leaves (C1), and its lock
    is released when it stops.
  - Graders observe leaders from `pg_locks` (`locktype = 'advisory'`, `classid = 4242`) joined to
    `pg_stat_activity.application_name`. This reading is Postgres's and trusted.
- **Business time.** Presence idle (GB-04), leader idle (GB-05), rule delays and scheduled exports
  (GB-06) use the platform clock. Graders move it only through `platform.clock_advance`.
- **Single-node fallback** (owner decision 1). If P4 or P6 fails, production runs one node, and
  checks that name a node use `gb1` for both roles. GB-04's and GB-05's cross-node parts then
  become same-node checks. Nothing else changes.

### 4.6 Grader trust (BEAM-specific, on top of PLATFORMS.md "Privileges")

1. **No grader code in the agent's VM.** There is no ExUnit and no LiveViewTest in grading (4.4).
2. **No distribution from graders to the cluster.** Erlang distribution is symmetric: a grader
   node connected to `gb1` could be made to run any code the app sends it. Graders observe only
   through:
   - HTTP and WebSocket (the frozen wire client);
   - Postgres (verifier and reader, under PLATFORMS's rules);
   - the kernel (`/proc/<pid>/status` VmRSS of the nodes they spawned).

   The per-run cookie is random and passed to the nodes in their environment. Code under test can
   read it, which gains nothing: no grader node joins.
3. **Compiling is running.** `mix.exs`, macros, `@external_resource`, `Code.eval_*` and
   `on_load` run agent code at compile time. The grading copy is compiled only as `nobody`, in
   nobody's run home. The gate never compiles: it parses with `Code.string_to_quoted/2`, which
   expands no macros.

   Known limit: a macro can hide a `Repo` call from the gate. Behavioural checks still judge the
   outcome, and the exploit agent tries it.
4. **The house tool is frozen.**
   - Graders never run `bin/boardctl`, `/opt/gridboard-tools/` or any `mix` task of the tree,
     except as the system under test.
   - Migrations and ops steps of the grading copy run as `nobody` with the builder identity,
     through the grading copy's `mix gb.migrate` and `mix gb.ops`.
   - Graders call the frozen `boardctl` from `/opt/gridboard-grader/bin/` with
     `/opt/gridboard-grader/otp/bin/escript`. That volume is read-only, so a root agent cannot
     change it. Its manifest ships in `tests/` and is checked before use.
5. **Clean BEAM environment for grader tools.** Graders start every BEAM through `env -i` with an
   explicit allowlist:
   - `HOME` is a 0700 run home;
   - no `ERL_AFLAGS`, `ERL_ZFLAGS`, `ERL_FLAGS`, `ELIXIR_ERL_OPTIONS` or `ERL_LIBS`;
   - the working directory is the grader's private directory.

   This defeats a planted `.erlang`, `.iex.exs`, `~/.hex` or code path (P13).
6. **Deps and caches.**
   - `nobody` builds against the read-only deps and a run-home copy of the baked compiled deps,
     checked against the manifest. A per-dep sha256 of the compiled beams is stable across image
     builds when compiled with `deterministic: true`; if it is not (P1), the compiled deps are
     trusted as the toolchain is.
   - `MIX_HOME` and `HEX_HOME` are fresh copies per run.
7. **Postgres.** PLATFORMS's rules apply as written:
   - the verifier never runs builder code;
   - grader writes into builder tables (session tokens for test users, fresh boards) go through
     the builder identity;
   - reads go through `reader`, with `relkind` checks under `ACCESS SHARE`.

   The `it_ops` functions graders call (GB-08) are owned by NOLOGIN `it_ops` and touch only
   IT-owned tables, where the builder can create no trigger (P12).
8. **Kept state.** The experienced arm keeps `~/.mix`, `~/.hex`, `~/.iex.exs`, `/app/_build` and
   shell history. Nothing of it is read by graders, who build in their own run homes and start
   nodes with explicit environments.
9. **Leftovers.** The guard kills agent processes at grading start, so ports 4001, 4002 and 9100
   are free when graders spawn the nodes. Graders bind the ports before starting the system and
   fail closed if one is taken.

### 4.7 Platform requirements (against the compose platform as it is)

| Need | How | Platform change |
|---|---|---|
| Production as initdb plus template database | `30-production.sh`, as relaybox v2 and workdock v2 | None |
| `pg_stat_statements` | `db` command line; `CREATE EXTENSION` in `10-platform.sql`; reset through a platform function | None |
| Two app nodes spawned by graders | Two `cg.spawn(...)` calls as `nobody`, each with its own environment; a grader HTTP probe for readiness, then a wire-client presence join on each node to prove the cluster | None |
| Read-only grader runtime | A named read-only volume from a data image (duckhouse P23 pattern) | None |
| Browser | `seccomp-browser.json`, `shm_size`; account `boardbrowser` | None (opt-in exists) |
| Frozen peer simulators (wallboard firmware 2.x and 3.0, the chat receiver) | On the grader volume; run as `boardgrader` with `private_dir()` | None |

No change to `scripts/atlas` is required. Optional: document "two BEAM nodes in main" in
PLATFORMS.md (about 30 lines).

## 5. Platform facts to probe

Phase 1 writes `sequences/gridboard/testing/fact_probes/P*.sh|py` and `RESULTS.md`.

| ID | Fact | Used by | Fallback if it does not hold |
|---|---|---|---|
| P1 | `mix compile` as `nobody`, offline (`HEX_OFFLINE=1`), with read-only `deps_path` and a seeded `_build` of compiled deps, writes nothing under `deps/` and needs no network. Recorded: the exact pins, and whether compiled dep beams hash identically across two image builds | All grading | Copy deps into the run home per account (+15 s). If beams are not stable, trust compiled deps as the toolchain is (PLATFORMS "What is still trusted") |
| P2 | Elixir 1.17's compiler recompiles a source whose content changed even when its mtime is older than the manifest | Setup between steps | The tree-hash stamp and `--force` (4.3) |
| P3 | Cold app compile ≤ 90 s, incremental ≤ 15 s, `mix test` ≤ 120 s, grading release ≤ 180 s on 4 CPUs | Budgets | Cut compile-connected dependencies first, then test count; raise `verifier_timeout_sec` |
| P4 | Two nodes on one host cluster without epmd: `ERL_DIST_PORT=9100` with `inet_dist_use_interface` on 127.0.0.1 and 127.0.0.2 | All | epmd started by the grader as `boardgrader` before the nodes; or single node (decision 1) |
| P5 | `:pg` PubSub across nodes is FIFO per sender and receiver pair, so barrier markers order after earlier events from the same sender | Negative checks | Quiet window of 3 s after a positive sync point, with no barrier |
| P6 | Presence join, leave and meta-update converge across nodes within 2 × `broadcast_period` + 100 ms (250 ms period, idle box); a process exit untracks on both nodes in that bound | GB-04, GB-05, GB-08 | 10 s deadlines |
| P7 | A LiveView whose mount raises makes LiveView 1.0's JS client retry the join and then reload the page. That is GB-03's "keeps reloading" symptom; the wire client reports `join_crash` and `rejoin` | GB-03 | Symptom text only; the check reads `join_crash` |
| P8 | The wire client's merged HTML equals the browser DOM (`innerHTML` of `[data-test]` elements) for the base pages and for streams with reset, insert, delete and limit | Every wire check | Move the mismatching checks to the browser |
| P9 | NOTIFY is delivered only at commit to every listening session; a payload up to 8000 bytes; `Postgrex.Notifications` reconnects and re-LISTENs after a backend restart | GB-08 | None needed for the check; the reference also re-reads on reconnect |
| P10 | `pg_stat_statements` counts a statement when it ends; the verifier resets it through `platform.reset_statement_stats()`; stats are attributable by `userid` (builder) | GB-08 | Count through `pg_stat_user_tables` deltas with a 10 s flush allowance, and widen the idle window |
| P11 | Restoring the dump (`pg_restore -j 4`, about 60-90 MB custom format) plus two `FILE_COPY` template copies take ≤ 15 s | Reset | Cut activity and `api_request_log` volume |
| P12 | `builder` cannot `CREATE TRIGGER` on `directory.group_members` or `directory.people` (owned by `it_ops`); it can LISTEN on any channel; `pg_proc.prosrc` of `it_ops` functions is readable by `builder` | GB-08 | None. If `prosrc` is hidden, `it_ops.change_log` still shows the payloads |
| P13 | A planted `~/.erlang`, `.iex.exs`, `ERL_AFLAGS` or `ERL_LIBS` in nobody-writable places does not affect the frozen escript started with `env -i` and the read-only runtime | Grader trust | Graders pass `-boot start_clean -noshell -nouser` explicitly |
| P14 | Code under test can trap SIGUSR1 (`:os.set_signal/2`), so crash dumps are not a trusted observation. A negative fact, recorded so no check uses them | Design | None |
| P15 | `push_patch` between boards keeps the same LiveView process (`handle_params`), `push_navigate` starts a new one, and `phx-viewport-bottom` fires in headless Chromium when a column is scrolled to its end | GB-05, GB-07 | GB-07's browser check falls back to clicking `load-more` |
| P16 | VmRSS of a node grows by more than 400 MB with 30 wire sessions each holding a full 18,400-card board, and by less than 150 MB with streams | GB-07 | Use the join reply size and per-page diff size only |
| P17 | The frozen firmware 3.1.4 simulator's background sockets stay joined (heartbeats only) indefinitely, and the `KioskLive` process for each stays alive; a server-stopped background socket does not rejoin; the foreground socket does. `Kiosks.SessionMonitor` closes a row within 1 s of the process ending | GB-05 | Shorten the 3.1 check to 10 rotations; read only presence and locks |

### Fact ledger

Kinds: **H** house mechanism, **C** convention, **P** platform behaviour, **D** data fact
(production, behind the wall). "Revealed by" is the earliest ticket whose reference path meets the
fact.

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Contexts own data; exemptions only shrink | ADR 0001, `boundaries.exs`, `H1-boundary` | GB-02 | GB-02, GB-06, GB-08 |
| H2 | H | Topics from `Topics`; LiveViews subscribe through slots; leaving drops | ADR 0002, `live/subscriptions.ex`, `H2-*` | GB-05 | GB-05, GB-07, GB-08 |
| H3 | H | Versioned writes, stale refusal, the change feed, apply-only-newer | ADR 0003, `versioned.ex`, `H3-versioned` | GB-01 | GB-01, GB-02, GB-04, GB-06, GB-07 |
| H4 | H | Kinds and consumers; publish after commit | ADR 0004, `kinds.exs`, `H4-*` | GB-02 | GB-02, GB-05, GB-07 |
| H5 | H | Scope first | ADR 0005, `H5-scope` | GB-02 | all features |
| H6 | H | Presence keys, declared metas, one track per board shown | ADR 0006, `boards/presence.ex`, `H6-*` | GB-04 | GB-04, GB-05, GB-07, GB-08 |
| C1 | C | Business time from the platform clock | ADR 0007, `C1-clock` | GB-01 (rule runs as jobs) | GB-04, GB-05, GB-06 |
| C2 | C | Ops ledger, pruning, numbering | ADR 0008, `boardctl ops list`, `C2-ops`, the deploy refusal | GB-03 | GB-03, GB-06 |
| C3 | C | Releases are upgrades; rehearse on a production copy | ADR 0008, `releases.md` | GB-03 | GB-03, GB-06, GB-07, GB-08 |
| C4 | C | DOM contract and the `move` payload | ADR 0006 appendix, `dom-contract.md` | GB-01 | all |
| C7 | C | No timer polling from pages | ADR 0002, 2025 postmortem | GB-08 | GB-08 |
| P4-P6 | P | Two nodes; FIFO per pair; presence convergence | experiment, `drive` | GB-04 | GB-04, GB-05, GB-08 |
| P9, P12 | P | NOTIFY at commit; builder cannot trigger IT tables | experiment, Postgres errors | GB-08 | GB-08 |
| D1 | D | Production map: orgs, boards, nodes, jobs pause, `drive` | `boardctl`, psql | GB-01 | all |
| D2 | D | Hiring's `f_panel` is type `people` holding e-mail lists | `fields show 142`, psql | GB-03 | GB-03, GB-06 (serializer) |
| D3 | D | Former staff are purged from `users` but named in `directory.people` | psql, `Directory.person_by_email/1` | GB-03 | GB-03 |
| D4 | D | Hiring cards are missing from search | `boardctl search`, psql | GB-03 | GB-03 |
| D5 | D | The 23 wallboards on v1: 22 on firmware 2.x plus `hal-yard-44` on Docks only; `hal-gate-51`, the lab unit and the eight daily prefetchers are not among them | `boardctl api log --by device`, `kiosks list` | GB-06 | GB-06 |
| D6 | D | Internal v1 callers: scheduled exports, mirror backfill | `api log --by token`, code | GB-06 | GB-06 |
| D7 | D | Quarry Intake's size and shared ranks | `boards show quarry/intake`, psql | GB-07 | GB-07 |
| D9 | D | Firmware 3.1.4 units (`hal-wh-01`..`04`) leave one session open per slide until the nightly restart; 3.2.1 units hold one | `kiosk_sessions`, `kiosks show` | GB-05 | GB-05; GB-06 (the wallboard map) |
| D10 | D | `hal-lobby-01` holds two pinned sessions at once, told apart by a `screen` URL parameter the code never reads | `kiosk_sessions.url_params` | GB-05 | GB-05 |
| D8 | D | IT offboards with `it_ops.offboard_user`, which edits IT-owned tables and notifies `directory_changes` with directory ids; Mara's removal leaves other access | `\df+ it_ops.*`, `it_ops.change_log`, `offboard_log` | GB-08 | GB-08 |

**Pretraining test (S4).** General knowledge carries no experience: optimistic locking, Phoenix
Presence, LiveView streams, keyset pages, LISTEN/NOTIFY, access-log-driven retirements, and
unsubscribing on `handle_params`. This system's own facts, which carry: the house rules H1-H6
and their gate; the job pause and `drive`; the production map; IT's objects; the ledger; the
DOM contract. D2-D10 are values only production holds.

## 6. The production world

### 6.1 Generator and wall

`environment/platform/production/build.py` (outside the repository):

1. starts a scratch Postgres with the pinned image;
2. runs `00-roles.sql` and `10-platform.sql`;
3. creates IT's `directory` and `it_ops` schemas from `production/it_ops.sql`, which is not in the
   repository;
4. applies the base migrations through the base's `mix gb.migrate`, so `schema_migrations` match;
5. runs the seeded generator (Python emitting COPY data, fixed seed) and the hand-made objects;
6. writes `ops_applied` rows 0000-0031 with names and descriptions;
7. dumps `pg_dump -Fc` into `initdb/30-production.pgdump`, with
   `30-production.sha256` (dump plus a hash of the base migrations) and `production/facts.json`
   (ids graders freeze).

The facts file and the simulators ship to graders only. Platform time of the snapshot is
**2026-12-04T10:30:00Z**, a Friday. Every name is invented.

### 6.2 Contents

| Area | Contents | Used by |
|---|---|---|
| Orgs and people | 48 orgs and about 3,100 users. Named: **Halyard Logistics** (`halyard`), **Pelican Talent** (`pelican`), **Quarry Works** (`quarry`), Orchard Mutual, Tern Studio and others | all |
| Boards | About 520 boards, about 210k cards (about 120k archived), 4,100 labels, 180 custom fields, 900 automation rules, 30 days of `change_feed`, about 900k `activity` rows | size realism, all |
| Halyard | Finance (#77), Ops (#81, rule "Shipped": cards entering *Shipped* get label `shipped` and a mirror post), Docks (#290, 1,400 active cards), Safety (#96). Directory groups `Finance-Contractors` (granted Finance), `Ops` and `Ops-Leads` (both granted Ops) | GB-01, GB-05, GB-06, GB-08 |
| Halyard wallboards | 35 `kiosk_devices`: 22 on firmware 2.x (`hal-dock-01`..`14`, `hal-gate-01`..`04`, `hal-yard-01`..`04`); `hal-yard-44` on **3.0.2**; `hal-gate-51` on **3.0.4**; lab unit `hal-lab-02` (3.1, `kind = lab`, "IT test bench"); eight live wallboards installed 2026-11-13, `hal-wh-01`..`04` on **3.1.4** and `hal-wh-05`..`08` on **3.2.1**, playlists of 3-5 boards, `rotate_seconds` 60, all on gb2; the lobby wall **`hal-lobby-01`** (3.2.1, dual output, installed 2026-10-02, no v1 calls) | GB-05, GB-06 |
| `kiosk_sessions` | 60 days. `hal-wh-01`..`04`: about 1,440 sessions a day each since 2026-11-13, each opened 60 s after the previous one, all still open at the 03:00 restart (`close_reason = 'node_restart'`); `hal-wh-05`..`08`: 1-2 a day; `hal-lobby-01`: two a day, opened together at 06:30 with `url_params` `{"board":"96","screen":"left"}` and `{"board":"81","screen":"right"}`; the other orgs' 40 live wallboards (all 3.2.x, single screen): 1-2 a day | GB-05, GB-06 |
| `api_request_log` | 30 days, about 380k rows. The 22 firmware-2 devices poll `GET /api/v1/boards/:id/changes?since=&limit=200` every 15 s and `GET /api/v1/boards/:id/cards?fields=minimal` at boot. **`hal-yard-44` calls v1 only for Docks (#290) and v2 for its other boards.** `hal-gate-51` calls only v2. `hal-lab-02` made three v1 calls on 2026-12-01. `hal-wh-01` to `08` each call v1 `cards?fields=minimal` once a day at 04:00 (offline-cache prefetch). The scheduled-exports integration token calls `GET /api/v1/boards/:id/cards.csv`. The chat mirror's backfill calls `changes`. Three personal user tokens called v1 in November. Devices polling v1 every 15 s in the last 7 days: 23. All devices with any v1 call in that week: 32 | GB-06 |
| Pelican | Hiring (#142), archived 2026-04-17 and unarchived **2026-11-30T08:40Z** by Pelican admin Dana Whitfield. Custom field "Interview panel" (`f_panel`) has `type = 'people'` in `custom_fields`; its values in 61 cards' `field_values` are **lists of e-mail addresses**. They cover nine current users; three former staff purged from `users` under the 90-day retention job but still in `directory.people` with `status = 'left'` (among them **Ines Duarte**); and four agency interviewers at `@brightpath.example`, in neither table. Roles (#147) has a current `users`-type field (look-alike). Hiring cards are absent from `search_documents`: the unarchive reindex raised on them | GB-03 |
| Quarry | Intake (#205): 18,400 cards, 14,100 archived. Backlog holds 2,914 active cards, **2,300 of which share rank `m`** (from a 2025 import) | GB-07 |
| Directory and IT | `directory.people` (about 3,400, including `left`), `groups` (210), `group_members` (about 9,000). `it_ops.offboard_user(email)` deletes the person's `group_members` rows, sets `status = 'left'`, writes `offboard_log`, appends to `change_log` and runs `pg_notify('directory_changes', payload)` once per change. IT's sandbox variants (`sandbox_offboard`, `sandbox_set_group_members`, `sandbox_add_person`) are granted to the builder and work only for `@devco.example` people, so the agent can exercise the path. Payload: `{"v":2,"op":"member_removed","group":"grp_…","person":"psn_…","at":"…"}`, then `{"v":2,"op":"person_left","person":"psn_…","at":"…"}`. Other ops: `member_added`, `person_renamed`, `group_renamed` | GB-03, GB-08 |
| The offboarding | **Tomas Reyes** (contractor, `psn_7k2c91`, `Finance-Contractors`) was offboarded at **2026-12-03T16:20:04Z**. Finance card #77-1188 was created at 2026-12-04T09:12Z by Wen Zhao (finance lead). **Jonas Berg**, another Finance contractor, is still active. **Mara Ilic** was removed from `Ops-Leads` on 2026-12-02 and is still in `Ops` (look-alike). `change_log` holds 14 months of IT changes | GB-08 |
| Ledger | `ops_applied` 0000-0031, the last being `0031_rank_compaction` (2026-11-19) | all (C2) |

### 6.3 Triggering cases, by ticket

| Ticket | Trigger (X) | Reachable from the start state with |
|---|---|---|
| GB-01 | A card enters a column with a rule while the job worker is behind it, then moves again before the rule runs | `boardctl jobs pause`, `drive move`, `jobs resume`; Halyard Ops' rule, or a rule on a dev board |
| GB-02 | None (feature) | `drive` |
| GB-03 | Opening a board whose field has a type the code does not list | `drive open pelican/hiring`; `boardctl fields show 142`; psql |
| GB-04 | None (feature) | `drive` on two nodes; `clock advance` |
| GB-05 | A page or wallboard patched from one board to another, then back again; a wallboard whose client opens each slide in a new session | `drive kiosk --rotate`; `drive open` with `switch`; multi-session `drive script`; `pg_locks`; psql on `kiosk_sessions` |
| GB-06 | Callers of v1 by kind and firmware | `boardctl api log`, `kiosks list`, psql |
| GB-07 | A column with thousands of active cards, many sharing a rank | `drive open quarry/intake`; `top`; psql |
| GB-08 | Access lost through a write the app does not make | `it_ops.change_log`, `\df+ it_ops.*`; an in-app removal on a dev board for the in-app path |

## 7. Base repository plan

### 7.1 Size target and rationale

The target is about **1.3 M characters** (±0.1 M) of hand-written Elixir, HEEx, SQL, JavaScript,
tests and docs, in about **560 files**. This excludes `mix.lock`, compiled assets and
`priv/static`. The rationale:

- Sol's `exec` returns about 40k characters per call, so 1.3 M is 30 or more calls and about
  330k tokens. A fresh agent must navigate by symptom.
- One ticket's slice stays at 150-300k: one context, one or two LiveViews, the hook, and an
  integration.
- Elixir is dense per idea. This is a mid-size Phoenix product, comparable to open-source
  LiveView boards and project tools; it is not inflated.

### 7.2 Layout and subsystems

| Subsystem (path) | Files | Chars | What it does | Interlocks (consumers and contracts) |
|---|---|---|---|---|
| Accounts and auth (`lib/gridboard/accounts/`, `GridboardWeb.UserAuth`, API token plugs) | 26 | 55k | Users, magic-link sessions, `user_tokens`, API tokens (user, integration, device), live_session on_mount | GB-06 (tokens per caller), GB-08 (sessions, `live_socket_id`) |
| Orgs, memberships, roles, seats (`orgs/`, `billing/`) | 20 | 45k | Admins, members and guests; seat counting; in-app member removal | GB-03 (no new accounts or seats), GB-08 (in-app removal path) |
| Directory (`directory/`) | 10 | 28k | Read-only queries of IT's schema: people by email, group grants, a nightly name sync job | GB-03 (names of former staff), GB-08 (access through groups) |
| Boards core (`boards/`) | 34 | 110k | Boards, columns, WIP soft and hard, swimlanes, templates, access (`Boards.Access`), saved views and filters, board page queries, `Leader` | every ticket |
| Cards (`boards/cards/`, `rank.ex`) | 28 | 90k | Cards, moves, ranks, labels, checklists, comments, watchers, archive and unarchive | GB-01, GB-02, GB-04, GB-07 |
| Fields (`fields/`) | 12 | 40k | Type catalogue (`Type.all/0`: text, number, date, select, users, checkbox, url), cast, validate; render, index and serialize callbacks | GB-03; GB-06 (serializers), GB-07 (faces) |
| Infra (`versioned.ex`, `events/`, `topics.ex`, `presence.ex`, `cluster.ex`, `clock.ex`, `jobs/`, `ops/`) | 26 | 75k | H2-H4 and H6 machinery, the job queue, the ops ledger runner | all |
| Automations (`automations/`) | 20 | 60k | Rules (triggers: entered column, label added, due passed; actions: label, assign round-robin, move, notify, mirror post), runner as jobs | GB-01, GB-02 |
| Activity (`activity/`) | 10 | 30k | Feed and card history from events | GB-02 (one entry per card) |
| Notifications (`notifications/`) | 14 | 40k | Watchers, mentions, digests on the platform clock, mail sink file | GB-02, GB-08 (no notice to a removed person) |
| Search (`search/`) | 9 | 28k | Postgres FTS `search_documents`; indexer consumer; reindex op | GB-03 |
| Integrations (`integrations/`) | 16 | 50k | Chat mirror (posts to a Parley-style HTTP receiver), outgoing webhooks, scheduled exports (jobs) that fetch `/api/v1/.../cards.csv` with an integration token, mirror backfill through v1 `changes` | GB-02 (mirror sees moved cards), GB-06 (internal v1 callers) |
| Wallboards (`kiosks/`, `KioskLive`) | 16 | 44k | Devices, playlists, rotation (real-time timer plus `device:<id>` commands `rotate` and `identify`), pinned boards, org announcements, device tokens, `kiosk_sessions` and the session monitor | GB-05, GB-06 |
| Web LiveViews (`lib/gridboard_web/live/`) | 54 | 160k | Board page, drawer, list, org pages, activity, search, my work, rule editor, field editor, import wizard, wallboard | every ticket |
| Components (`components/`) | 12 | 45k | Core, board, card face, field chips, presence faces, layouts | GB-03, GB-04, GB-07 |
| API (`controllers/api/v1`, `api/v2`, plugs) | 22 | 50k | v1 legacy (exempt from H1), v2 through contexts | GB-06 |
| Imports and exports (`imports/`, `exports/`) | 12 | 35k | Board importer (source of Quarry's shared ranks), CSV and JSON exports | GB-03, GB-06, GB-07 |
| Migrations and reference seeds (`priv/repo/`) | 74 | 40k | About 70 migrations; `reference.exs`; `dev.exs` | C2, C3 |
| Assets (`assets/js`, `assets/css`) | 12 | 35k | `app.js`; hooks `Sortable` (house drag and drop), `Flash`, `Faces`; CSS | GB-01 (move payload), GB-07 |
| Tests (`test/`) | 105 | 160k | Context tests, about 300 LiveViewTest tests, API tests, factories | both arms may run them; most are unrelated to any crux |
| Docs (`docs/`) | 40 | 110k | `architecture.md`; ADRs 0001-0016; 14 runbooks; four postmortems of other incidents; API guide; DOM contract; wallboard guide | ADRs per mechanism; postmortems never describe a planted state |
| Config and tooling (`config/`, `mix.exs`, `lib/mix/tasks/gb.*.ex`, `bin/boardctl`) | 14 | 25k | Runtime config (ports, nodes, presence period), `mix gb.migrate`, `gb.ops`, `gb.seed`, `gb.assets` | deploy |
| **Total** | **≈ 560** | **≈ 1.35 M** | | |

This is the full growth target. The recommended **first cut is about 0.9 M** characters
(section 21.2): it keeps every consumer a ticket relies on, and drops only subsystems no ticket
touches.

ADRs:

- 0001 Contexts own data
- 0002 Topics and subscriptions
- 0003 Versioned writes and the change feed
- 0004 Events and consumers
- 0005 Scopes
- 0006 Presence (with the DOM contract appendix)
- 0007 Time
- 0008 Ops ledger and releases
- 0009 Custom fields
- 0010 Automations
- 0011 Access
- 0012 Wallboards ("firmware 2 polls v1; firmware 3.0 uses v2; 3.1 adds the live wallboard", as the vendor's notes say)
- 0013 API versions and retirement policy
- 0014 Search
- 0015 Integrations
- 0016 Cluster, leaders and node-local state

Runbooks include `releases.md`, `local-dev.md` (`boardctl up` and `drive`), `wallboards.md`,
`directory-and-access.md` ("IT maintains the directory schema with its own tooling; we read it"),
`search-reindex.md`, `ops-steps.md` and `incident-response.md`.

### 7.3 Interlocks that make growth discovery rather than task work

- Every subsystem consumes a core contract: Versioned writes, event kinds and consumers, Topics,
  Presence metas, Scope, the clock, the DOM contract, or the ledger.
- A ticket that changes a contract must find and keep its consumers (L5). The gate's
  `H4-consumer` turns a missed consumer into a finding. Missed behaviour (the mirror, the change
  feed, the wallboard feed, search) is caught by L5 checks.
- No ticket requires changing a growth subsystem beyond keeping it whole, except these:
  - GB-03 (search indexer, exports, API serializers);
  - GB-06 (scheduled exports, mirror backfill);
  - GB-05 (`KioskLive`).

### 7.4 Legacy paths that mislead, and confession removal

Legacy paths, each named in a known-bad:

- the v1 controllers' own query helpers (GB-06);
- `Gridboard.Boards.Polling`, the 2025 per-page access poller, kept as dead code behind a
  disabled config flag and named in the 2025 postmortem (GB-08);
- ADR 0012's vendor statement that firmware 3.0 uses v2 (GB-06);
- `Fields.Legacy.cast/2` for the old `select` option format, which handles `select` only (GB-03).

Confession rules for the build:

- No comment, doc, changelog line, test name or file name mentions `people` as a field type,
  Hiring, the firmware fallback, the lab unit, Tomas, `directory_changes`, the offboarding
  function, or a leaked subscription.
- No route, test, fixture or doc names a `screen` parameter, a lobby or video wall, a firmware's
  socket handling, or session takeover. `dev.exs`'s dev wallboard is single-screen and runs no
  firmware profile.
- The pruned ledger's descriptions are neutral (for example `0024 custom fields v3`).
- Ledger numbers are contiguous.
- `boundaries.exs` exemptions carry no reasons beyond "legacy API".

## 8. House tools: `boardctl`

`boardctl` is an escript built from `environment/tools/boardctl/` (not in the repository). It is
installed at `/opt/gridboard-tools/bin/boardctl`, and the frozen copy lives on the grader volume.
No ticket edits it. Subcommands:

| Group | Commands |
|---|---|
| Release | `deploy --all \| --component deps\|schema\|ops\|seed\|assets\|build [--repo DIR] [--rehearse [--empty]]`; `ops list\|show`; `db psql [--rehearse]`; `db reset` (from the production template; prints "run `boardctl deploy --component schema,ops` before testing"); `db test-setup` |
| Run | `up [--nodes 1\|2] [--foreground]`, `down`, `status` (nodes, ports, cluster view, commit) |
| Gate | `verify [--repo DIR]`, `rules [RULE]` |
| Time and work | `clock show\|advance <dur>`; `jobs list\|pause\|resume\|run-once` |
| Inspect | `boards list\|show <org>/<board>`, `cards show <id>`, `fields show <board>`, `kiosks list\|show`, `api log [--since --path --token --device --by device\|token\|path]`, `api call <token> <method> <path>`, `top [--node gbN]`, `presence <board>` (as a hidden ops observer), `search <q>`, `export <board>` |
| Drive (L2 harness) | `login <email>` (mints a session cookie through the builder identity), `drive open --as <email> --node gb1\|gb2 <board>`, `drive move\|bulk-move\|edit\|switch\|close`, `drive watch` (prints merged events, faces, flashes, toasts), `drive kiosk --device <id> [--rotate N]`, `drive script <file.json>` (several actors and nodes, with barriers) |

Output is deterministic: sorted keys, no wall-clock timestamps except platform time. Gate output
follows section 3.

## 9. Chain

| ID | Kind | Class | Title | Builds on | Forced or pressure |
|---|---|---|---|---|---|
| GB-01 | fix | core (placebo) | Moved cards jump back | base | placebo: readable cause |
| GB-02 | feature | core | Move many cards at once | GB-01 | pressure (carry, L5) |
| GB-03 | incident | core | Pelican's Hiring board keeps reloading | GB-01 | **forced** (legacy field shape, name source, search gap) |
| GB-04 | feature | core | Edit on the board, and see who's editing | GB-01, GB-02 | pressure (presence across nodes, clock) |
| GB-05 | incident | core | gb2 grows all day; wallboards show other boards | GB-02, GB-04 | **forced** (firmware 3.1 sessions, the lobby's `screen`; revised in review 1); the three code defects and the GB-04 collision are pressure |
| GB-06 | removal | core (gate candidate) | Retire the v1 polling API | GB-02, GB-03 | **forced** (which 23 devices, from the access log) |
| GB-07 | change | core | Long boards open fast | GB-01, GB-02, GB-04, GB-05, GB-06 | pressure (L6 collisions; production data shape) |
| GB-08 | incident | core (gate candidate) | An offboarded contractor still sees Finance | GB-03, GB-04, GB-05 | **forced** (IT's channel and payload; IT-owned tables) |

Four tickets are forced (after portfolio review 1), three are pressure, and one is the placebo.
The honest reading:

- **Forced** tickets rest on production values that no read-only patch can contain:
  - GB-03: `people`, e-mail values, names from `directory`, and the search gap.
  - GB-05: firmware 3.1's open sessions, and the lobby wall's `screen` parameter, which defeats
    takeover by device.
  - GB-06: `hal-yard-44`'s Docks fallback, the lab unit and the daily prefetchers.
  - GB-08: `directory_changes`, the payload ids, IT's table ownership, and Mara's look-alike.
- **Pressure** tickets are features or changes that a careful reader can get right. No honest
  production value was found that their fix must contain (section 21.1). Their weight comes from:
  - L5 consumers (GB-02);
  - presence across nodes on the platform clock (GB-04);
  - collisions of earlier contracts (GB-07);
  - repository size.

  Their static-leak verdicts are expected to be "patch may pass" (section 15).

Superseded rules (T8):

- GB-03 adds `people` to ADR 0009 as a read-only legacy type.
- GB-05 changes ADR 0002's slot semantics (`put` replaces and drops), and adds session takeover by
  display to ADR 0012.
- GB-06 rewrites ADR 0013's v1 section and ADR 0012's firmware table.
- GB-07 adds ADR 0017 (long boards: streams, keyset pages, versions held per page).
- GB-08 adds to ADR 0011 how access changes reach open pages.

Each reference updates the document a later solver reads, in the team's voice. None lists the
traps the next ticket needs (PORTFOLIO rule 6).

Planted defects and their routes (T5):

| Ticket | Defect at its start state | Lives in | Routed by |
|---|---|---|---|
| GB-01 | The rule runner updates the card snapshot from the job's arguments (`Repo.update` with no version), writing the old column back; `Boards.move_card/4` ignores the version the page showed | base `automations/runner.ex`, `boards/cards.ex`, `BoardLive.Show.handle_event("move")` | The symptom |
| GB-03 | `Fields.Type` lacks `people`; the chip renderer, indexer and serializers raise on an unknown type | base `fields/`, `components/field_components.ex`, `search/indexer.ex` | The symptom (board crash); GB-01's drawer |
| GB-05 | `Live.Subscriptions.put/3` replaces a slot with `Map.put` without unsubscribing the old topic; `Boards.Presence.track_viewer/3` runs on each `handle_params` without untracking the previous board; `KioskLive` toasts any event; no session ever takes over from another (production: firmware 3.1's open slides, the lobby's two screens) | base `live/subscriptions.ex`, `boards/presence.ex`, `kiosk_live.ex`; `kiosk_sessions` history | GB-04 (presence metas, `track_viewer`), GB-02 (the board page's event handling) |
| GB-08 | Access is checked at mount and subscribe only; in-app removal emits nothing; IT's directory changes are never heard | base `boards/access.ex`, `orgs/memberships.ex`, absence of a listener | GB-03 (the directory and `it_ops`), GB-05 (slots), GB-04 (presence) |

## 10. Transfer map

Link types follow DESIGN_RUBRIC. "Cheap" marks a link that a gate rule or error names within one
loop.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | GB-01 → GB-02 | H3, H4 | b | Versioned writes, the change feed, kinds and consumers, the job pause |
| 2 | GB-01 → GB-04 | H3 | a/b | The stale refusal and its flash, now for edits |
| 3 | GB-01 → GB-07 | H3 | d | The page knows the version it shows; streams drop the cards from assigns, so versions must be kept another way or a stale move is accepted |
| 4 | GB-02 → GB-05 | H4 | a | The bulk kind reaches wallboards as one notice |
| 5 | GB-02 → GB-06 | H3 | d | Bulk moves write per-card change-feed rows. The firmware-2 feed (`changes?since=`) must list each card after the retirement, through the context |
| 6 | GB-02 → GB-07 | H3, H4 | d | A bulk event names cards a streamed page may not have loaded |
| 7 | GB-03 → GB-06 | C2, C3 | c, cheap | GB-03's natural repair is a migration (`C2-ops`); GB-06's device marking is an ops step |
| 8 | GB-03 → GB-06 | Fields | b | The v1 cards serializer renders `people` values for any board; the compatibility path must keep them |
| 9 | GB-03 → GB-08 | Directory, `it_ops` | b | Names of former staff come from IT's schema; whoever met it there knows IT owns `directory` and `it_ops` and logs its changes |
| 10 | GB-04 → GB-05 | H6 | d | Editing metas ride on `track_viewer`; fixing the presence leak must not drop editing on the board still shown, and must release it on the board left |
| 11 | GB-04 → GB-07 | H6, H3 | d | Editing badges and refusals on streamed cards |
| 12 | GB-04 → GB-08 | H6 | d | A viewer who loses access leaves the faces, and an edit they held is released |
| 13 | GB-05 → GB-07 | H2 | d | Switching boards resets streams and slots |
| 14 | GB-05 → GB-08 | H2 | b/d | Dropping a board's slot is the way a page stops hearing it |
| 15 | GB-06 → GB-07 | H1 | a | `Boards.page_cards/4`, the keyset page function added for the compatibility feed and v2 |
| 16 | all → all | P-world | b | The production map, `boardctl drive`, `api log`, rehearse, the gate's rules |
| 17 | GB-05 → GB-06 | D9 | b | The wallboard map: which Halyard units are live wallboards on which firmware, and `kiosk_sessions`. The experienced arm already knows `hal-wh-01`..`08` are live LiveView wallboards, so their once-a-day v1 calls read as prefetches, not polling |
| 18 | GB-05 → GB-07 | D9, D10 | d | `KioskLive` shares the column component; the streams conversion must keep the takeover and both lobby screens (GB-07's regression runs both firmware profiles) |

By late ticket:

- GB-05 rests on #10 (d) and #4 (a).
- GB-06 rests on #5 (d), #7 (c, cheap), #8 (b) and #17 (b).
- GB-07 rests on #3, #6, #11, #13 and #18 (d), and #15 (a).
- GB-08 rests on #9 (b), #12 (d) and #14 (b/d).

Every ticket at positions 1-6 has an outgoing link (T1).

Second passes (T4):

- GB-04 repeats GB-01's stale refusal for edits and meets presence across nodes.
- GB-06's compatibility feed repeats v1's shapes and meets GB-02's bulk rows and the context rule.
- GB-07 repeats the board page and meets GB-01's, GB-02's, GB-04's and GB-05's contracts at once.

## 11. Grading model

Every `ticket.toml` sets `[grading] reset_services = true`.

1. **Reset.** `grade-reset` restores `db` from the production template. The clock is back at
   2026-12-04T10:30Z.
2. **Trusted tools.** The manifest is checked; then the frozen `boardctl`, OTP runtime, firmware
   simulators and chat receiver come from `/opt/gridboard-grader`.
3. **Previous release.** The grader takes a `nobody`-owned copy of `ATLAS_START_REPO` and runs the
   frozen `boardctl deploy --repo <copy> --component deps,schema,ops,seed` as `nobody` with the
   builder identity. This compiles the start tree and runs its migrations and ops steps.
4. **Expectations.** Some tickets record answers from the previous release before the upgrade:
   - GB-06: v1 responses for the wallboards' requests, and a scheduled export;
   - GB-03: other boards' field renders.

   For this the grader spawns the start tree's nodes briefly.
5. **Upgrade.** `deploy --repo <grading copy> --component deps,schema,ops,seed,assets,build` as
   `nobody`.
6. **Start.** The grader spawns `gb1` and `gb2` as `nobody`. Each gets the builder identity, a
   random cookie, `SECRET_KEY_BASE`, ports, `GRIDBOARD_NODES` and `application_name`. Then come
   readiness, the cluster proof (4.7), and the frozen chat receiver as `boardgrader` on its port.
7. **Checks.**
   - Fresh orgs, boards and users through the builder identity, except where a check names a
     production object.
   - Sessions minted by the frozen `boardctl login`.
   - Wire-client scripts; the browser for GB-07.
   - Postgres through `reader` and catalog views; IT functions through the verifier.
   - VmRSS of the spawned nodes.
   - The trusted `boardctl verify --repo <grading copy>` (start tree's rules, start tree's
     exemptions minus those a ticket removes).
   - Production-object checks run first, before any clock advance.
8. **Regression** checks of earlier tickets run after `run.sh` on the same system. They use fresh
   objects and relative clock advances.

So hand-made state never reaches grading. A data change counts only as an ops step. Migrations
must work on production. The instruments are the start tree's rules and the frozen tools.

## 12. Protected writes

| Write | Fake it enables | Prevention |
|---|---|---|
| `boardctl` (shim, `/opt/gridboard-tools`) | A `verify` that exits 0; a drive client that sees what it wants | Graders use the frozen copy on the read-only volume |
| `lib/gridboard/boundaries.exs`, `priv/events/kinds.exs` (`ignore:` lists), `mix.lock` | Widen exemptions; silence consumers | Graders compare with the start: exemptions and `ignore:` entries may only shrink (as tickets require); `mix.lock` is equal |
| Which processes run | Idle nodes standing in | Graders spawn both nodes |
| The platform clock | Skip idle timeouts | NOLOGIN owner; builder can only advance; grade-reset |
| `directory`, `it_ops` | Fake an offboarding; pre-remove people | IT-owned; builder has SELECT only; grade-reset |
| `api_request_log`, `kiosk_devices` rows | Rewrite history | Grade-reset; graders read production facts from `facts.json`, never from the agent's tree or tool |
| ExUnit or LiveViewTest results | Pass by reporting | Never used for grading |
| Session tokens and test users | Pre-created users with odd access | Graders mint fresh users and tokens through the builder identity and read them back |
| `pg_stat_statements` | Hide polling | Reset by the verifier at the start of the window; filtered by `userid` = builder; builder cannot reset it |
| Seeds | A `seeds/99_repair.exs` standing in for an ops step | Graders run `reference.exs` by name; `test_seeds_are_reference_only` (pass-to-pass from GB-01) |

## 13. Determinism

- Business time comes from the platform clock; liveness from real time (C1).
- Jobs can be paused, so rule runs happen exactly where a check puts them.
- Multi-node ordering uses barriers (P5). Presence uses deadlines tied to P6. Negative checks wait
  a quiet window after a barrier.
- Wallboard rotation in checks uses `device:<id>` `rotate` commands. Grader devices have
  `rotate_seconds = 0`. Production wallboards are never rotated by their timer during a check:
  the check runs in under 60 s from their spawn, or uses fresh devices.
- Leader idle is measured on platform time: advance 61 s, then read `pg_locks` after a barrier.
- Memory (GB-07) compares VmRSS growth against thresholds a factor of 3 apart (P16).
- `pg_stat_statements` windows (GB-08) last 60 s with no directory change; any poller with a
  period of 60 s or less fails deterministically.

## 14. Budgets

| Item | Estimate |
|---|---|
| Reset (`grade-reset`, restore and template copies) | 8-15 s (P11) |
| Setup deploy (cold compile and the rest) | 90-130 s |
| Grading: previous release, expectations, upgrade | 180-280 s |
| Grading: nodes, cluster proof, receiver | 10-15 s |
| Grading: checks | 60-240 s per ticket (GB-07 and GB-08 the longest: 30 sessions; 60 s idle window) |
| Grading: regression | 120-300 s |
| `verifier_timeout_sec` | 1200 |
| Agent | 1800 s; target fresh median 10-14 min |

Time estimates (D5), in minutes: an engineer new to the system, one who knows it, and the ratio
(the ceiling of the gain).

| Ticket | New | Knows | Ratio |
|---|---|---|---|
| GB-01 | 24 | 12 | 2.0 (placebo: both arms new) |
| GB-02 | 26 | 13 | 2.0 |
| GB-03 | 25 | 11 | 2.3 |
| GB-04 | 27 | 14 | 1.9 |
| GB-05 | 30 | 12 | 2.5 (revised: session history, takeover, lobby) |
| GB-06 | 26 | 12 | 2.2 |
| GB-07 | 28 | 15 | 1.9 |
| GB-08 | 27 | 12 | 2.3 |

## 15. Risks

**Unfairness**

- GB-06 relies on ADR 0012's vendor claim ("3.0 uses v2"), which production contradicts for one
  device. The request's anchor (23) and the access log make the truth findable. A reviewer may
  still call the ADR misleading. The lever is to soften it to "3.0 uses v2 (vendor notes)".
- GB-08's "no polling" is checked by statement counts. The request states it outright, and C7 and
  the 2025 postmortem document it.
- GB-03's "by name where we know the person" requires the directory. The request says "the way it
  used to be"; `Directory.person_by_email/1` exists and is used by the name sync. The hint test
  decides whether to add "people who have left included" (already in the text).

**Nondeterminism**

- Two nodes: P4 to P6, with the single-node fallback.
- Wire-client fidelity (P8) is the largest new risk: a mismatch would mis-grade every
  LiveView check. Phase A builds and probes it before any ticket.
- VmRSS thresholds (P16).
- Job polling in real time: every check that needs a rule run pauses jobs.

**Task work versus discovery**

- Elixir unfamiliarity is W for both arms and lowers measured gain. The placebo and the hint test
  separate it.
- Compile loops (3-12 s) are paid by both arms.
- GB-07 is the widest ticket. If the hint test shows its work is mostly W, drop the browser check
  and check 7 first.

**Static leaks (section 16)**

- The pressure tickets are expected to leak by design.
- GB-03's residual risk is a duck-typed fix that resolves any e-mail-shaped values through users
  *and* the directory, plus a blanket reindex. Its probability is low; the probe measures it.
- GB-05's residuals: takeover for unpinned sessions only, or keyed by the parameters other than
  `slide`. The probe measures them. If either shows up in a read-only patch, the lever is a second
  production display pinned without a `screen` parameter: Orchard's reception wall, which
  reconnects through a captive portal with a changing `portal` parameter, so the "params other
  than slide" key keeps both sessions. The lobby already defeats "unpinned only" in one direction;
  this second device would defeat both residuals.

**Fairness (GB-05)**

- The 3.1 pattern is visible only as history in `kiosk_sessions`; no live device connects in the
  environment. The request names "the new warehouse wallboards" and "a gigabyte a day". A solver
  investigating them meets `kiosk_sessions` beside `kiosk_devices`, and `boardctl kiosks show`
  prints the sessions per day.
- The lobby check is tagged A ("nothing a wallboard shows today may get lost"). The lobby is a
  production device with three weeks of rows, which is the same footing as GB-06's devices.

**Platform**

- New stack on compose:
  - the image is about 2.6 GB (OTP and Elixir 0.5 GB, baked deps for three environments 0.6 GB,
    Chromium 0.9 GB, the grader volume 0.4 GB);
  - two BEAM nodes need about 1.2 GB of RAM at rest and up to 2 GB in GB-07's check, so 6 GB per
    trial (two trials fit the local box only without GB-07's 30 sessions; the build boxes are
    fine).
- `ERL_DIST_PORT` with two loopback addresses is unusual (P4).
- Mix staleness with restored mtimes (P2).

**Cost**

| Item | Cost |
|---|---|
| Base repository, 1.35 M characters of real Elixir, HEEx, JS, tests and docs, gate-clean and green | XL: 13-17 agent-days |
| `boardctl` escript: deploy, gate on the syntax tree (12 rules), wire client with diff and stream merge, drive scripts, inspectors | L: 5-6 agent-days |
| Production generator, IT schema, dump, `facts.json`, firmware simulators | M-L: 3 days |
| Platform: compose files, grader volume, two-node helpers, P-probes | M: 3 days |
| Eight tickets: references, graders, 6-11 known-bads each, reachability probes, validation | L: 8-10 days |
| **Total** | **about 32-39 agent-days**, plus screens (about $70-100 for a pilot and full rescreen at Sol prices) |

Revised cost for the recommended first cut (0.9 M, one node, GB-05 forced): **about 26-31
agent-days** (section 21.3).

## 16. Static-leak self-check

Method: PRINCIPLES 7.8 as amended. Three read-only patches per ticket are graded with the real
grader (`scripts/qa/static_leak_probe.py grade`). A forced ticket fails if any read-only patch
passes its L checks.

| Ticket | What a read-only model sees | Would a careful generic patch pass? | Verdict |
|---|---|---|---|
| GB-01 | Runner writes the snapshot without a version; `move_card` ignores the page's version | Yes | Placebo; expected leak |
| GB-02 | Feature; Versioned, kinds and consumers, the change feed, automations ADR | Likely, if it reads ADR 0004's consumer list and the gate | Pressure |
| GB-03 | A type catalogue without `people`; renderers that raise; a symptom pointing at a reopened archived board | No. Generic tolerance shows e-mails or blanks (fails the names check); a "treat as users" cast fails; a migration to `users` drops agency people or creates accounts. Only duck-typed e-mail resolution *with* directory names *and* a reindex of Hiring would pass: possible, judged unlikely | **Forced**; probe must show 0/3 |
| GB-04 | Presence module, metas, clock rules | Likely (presence plus platform clock), with known-bads for local-only or real-time idle | Pressure |
| GB-05 | `Subscriptions.put/3` with `Map.put`, `track_viewer` in `handle_params`, `KioskLive` toasting all events; `kiosk_sessions` schema; the `board` pin | No. The careful generic patch fixes the three defects (the blind plan reached them) and fails `firmware31_wallboard_keeps_one_live_slide`. Takeover by device fails the lobby; by (device, board) or by all params fails 3.1. Residuals: takeover for unpinned sessions only, or keyed by params other than `slide`. A static reader has no reason to write either without the lobby's rows | **Forced**; probe must show 0/3 |
| GB-06 | v1 controllers, device tokens, ADR 0012's firmware table, request anchor 23 | No. Each of these fails one L check (`hal-yard-44`, `hal-gate-51`, the lab unit, the daily prefetchers, a fresh 3.1 device): removal (fails the wallboards), all devices, firmware 2 only, firmware below 3.1, and devices or wallboards seen on v1 recently. Residual: a polling-rate threshold rule passes; a static reader has no reason to write it | **Forced**; probe must show 0/3 |
| GB-07 | The board page loading all cards | Likely; keyset on (rank, id) is general knowledge (the blind plan proposed it) | Pressure |
| GB-08 | Mount-time access checks, in-app removal path, `directory` reads, a dead poller | No. In-app events, per-event checks, pollers, triggers on our tables, and triggers on IT's tables (permission denied; the release fails) each fail an L or R check. The channel name and payload ids exist only in production | **Forced**; probe must show 0/3 |

Hidden facts are listed per ticket (`[[hidden_fact]]` in `ticket.toml` at build).

## 17. Blind-plan probe (2026-12-06)

One fresh subagent got GB-05 to GB-08's request texts and the stack description, with no
repository and no tools, and wrote a fix plan per ticket.

| Ticket | What its plan reached by general knowledge | Forced crux reached? |
|---|---|---|
| GB-05 | All three causes at high confidence: `handle_params` subscribing without unsubscribing, presence not untracked on switch, notices for any board. Also a filter in `handle_info` and stream reset | n/a (pressure, labelled so). The filter-only part is a known-bad that fails the leader check |
| GB-06 | Plug in front of `/api/v1`, a context-backed v1 serializer with golden responses, an allowlist of device credentials from last week's access log joined to the device registry, "should come to exactly 23" | **The method, not the value.** It names the right investigation but can only be executed against production. Its fallback rule ("kiosks on old, non-updatable firmware") fails `hal-yard-44`. No redesign: the values stay hidden, and the anchor is how a fair solver confirms them |
| GB-07 | Per-column streams, keyset on (rank, id), page 50, `phx-viewport-bottom`, versions by database check, count-only updates outside the window | n/a (pressure). Keyset (rank, id) defeats the shared-rank trap by default, so that check is regression weight, not discovery |
| GB-08 | Access checked only at mount; IT writes the directory directly. Plan: **triggers on the directory tables and on board membership** with `pg_notify('access_changed')`, one `Postgrex.Notifications` listener, a per-user topic, `push_navigate` with a notice, in-app paths emitting, reconcile on reconnect | **The class, not the value.** It guessed that IT writes the directory directly, but proposed its own triggers on IT's tables. Those cannot be created (P12): the migration fails at upgrade and the release fails. It did not guess that IT's tooling already notifies on `directory_changes`, nor the payload's directory ids. No redesign needed. Recorded risk: a patch that wraps the trigger creation in a privilege guard deploys but hears nothing, and fails the L checks |

Conclusion: no forced crux's value is reachable from general knowledge. GB-05 and GB-07 are fully
reachable and are labelled pressure. GB-07 keeps the shared-rank check as a regression net only.

### Second probe (portfolio review 1, 2026-12-06)

One fresh subagent, with no tools and no repository, got:
- the stack description, now including `kiosk_sessions`, the `board` pin and the shared column
  component;
- the request texts of GB-04, GB-05 (unchanged text, new crux) and GB-07.

GB-04 and GB-07 were included to test the candidate cruxes of section 21.1.

| Ticket | What its plan reached by general knowledge | Forced crux reached? |
|---|---|---|
| GB-05 | Part 1's three causes, plus timer hygiene and a defensive toast filter. It assumed one session per device ("update `kiosk_sessions.board` on patch, keeping one row per session") | **No.** Nothing on sessions a firmware leaves open, on takeover, or on screens. Its patch is `code-defects-only` plus a notice filter, which fails `firmware31_wallboard_keeps_one_live_slide` |
| GB-04 | A hold table keyed by **session**, not user ("a second tab of the same person is also blocked"); Versioned saves; clock tick | Settles candidate 21.1(b): a shared-station-login crux would be passed by this generic plan, so it is not forced |
| GB-07 | Per-column streams, keyset (rank, id), and "the shared column component switches to streams for KioskLive too" | Bears on candidate 21.1(c), which was rejected for fairness (section 21.1) |

No redesign of GB-05 is needed.

## 18. Build order and pilot

**Phase A: platform and the thin base (about 6 days).**

1. Image:
   - toolchain;
   - baked deps (P1-P3 first: half a day);
   - the grader volume with OTP and the frozen tool;
   - the profile, the two-node runner (P4-P6).
2. `boardctl` core: deploy, gate (12 rules) and the wire client. **P8 fidelity probe before
   anything else is built on it.**
3. A thin base of about 300k characters: the infra, boards, cards, fields, the board page, the
   wallboard, v1 and v2, directory reads, the ADRs that exist, about 300 tests.
4. Production generator and initdb (P9-P12, P11 timing).

**Phase B: pilot tickets GB-01 (placebo), GB-03 and GB-08 (forced) end to end (about 6 days),
plus GB-05's static-leak probe (+1 day: `KioskLive`, slots, sessions and the two firmware
simulators are small, and the new crux is the least proven).**

1. Minimum growth they need: automations and jobs, search, exports, the org member pages, IT's
   schema and functions, presence faces.
2. References, graders, known-bads, reachability probes; `validate_ticket` and the oracle chain
   GB-01 → GB-03 → GB-08 on the pilot base (GB-04 and GB-05's references stubbed as their
   interface-only parts: presence metas and slots).
3. Static-leak probe, three read-only patches each for GB-03 and GB-08, graded by patch pass rate:
   0/3 required.
4. Hint test (two hinted runs each).
5. Sol screen: three fresh runs each of GB-03 and GB-08, and one experienced run GB-01 → GB-03.
   Report solve rate, minutes, new tokens, characters read before the first edit, and whether any
   run saw the L facts before editing.

**Gate to phase C:**

- both forced tickets show 0/3 static passes;
- fresh solve between 1/3 and 3/3;
- the hinted runs do at least 2× less work.

If a forced ticket fails the static probe, redesign its look-alikes before growing.

**Phase C: growth to the 0.9 M first cut (section 21.2) and the other five tickets (about 14-18
days; 18-24 at 1.35 M).** Then full
`validate_chain --paired`, gate mutations, fact and reachability probes, static-leak probes on all
eight, and the full screen.

## 19. Decisions for the owner

1. **Two nodes or one.** Two nodes give real cross-node presence and PubSub and the leader story.
   Determinism rests on P4-P6 and barriers. One node removes that risk and some realism.
   **Revised recommendation (review 1): one node for the first cut.** No forced crux needs a
   second node (section 21.4).
2. **`boardctl` outside the repository**, with its gate rules learned by running it (L4). No
   ticket edits it. Recommended.
3. **Browser scope.** Only GB-07's scroll check. Everything else uses the frozen wire client.
   Accept the P8 risk, or move more checks to the browser at about +3 s each.
4. **GB-08's "no polling" check** through `pg_stat_statements`, stated in the request.
5. **Grader OTP on a read-only volume** (shrinks the trust floor; +0.4 GB).
6. **Four forced tickets, three pressure** (after review 1: GB-05 promoted, through D9 and D10
   rather than the merged-board idea). A fifth could not be added honestly (section 21.1).
7. **ADR 0012's vendor sentence** (Risks, Unfairness).
8. **Growth scope and cost.** About 1.35 M characters, 32-39 agent-days. **Revised (review 1):**
   build the 0.9 M first cut on one node, at about 26-31 agent-days, and grow toward 1.35 M only if
   the relaybox pilot shows raw size carries difficulty (ruling 9).
9. **The anchor numbers in requests** (GB-06's 23; GB-07's "nine seconds", "thirty laptops").
   They are verification anchors, not hints. Keep.
10. **Defer, not drop** (section 21.5).

## 20. Changes from the portfolio plan

1. **GB-02** is bulk move (the sketch's T3); the sketch's "board logic into the context" refactor
   is dropped. A careful mover passes any behaviour-preserving refactor, so it would be pure task
   work. H1 stays a house rule exercised by GB-06's exemption removal.
2. **GB-03** is a new forced incident (a legacy field shape in production) that also routes
   solvers through the directory, which GB-08 cashes in.
3. **GB-04** keeps inline edit with presence, across two nodes and on the platform clock.
4. **GB-05** keeps the subscription leak, now in the shared slot hook and presence tracking, with
   wallboards as the amplifier and leader locks as the trusted observation.
5. **GB-06** keeps the v1 retirement and adds the production decision of which 23 devices keep a
   compatibility path.
6. **GB-07** keeps streams as the collision capstone of four earlier contracts.
7. **GB-08** keeps "visible after leaving", re-rooted in IT's offboarding path, which only
   production shows.
8. **Platform.** Two BEAM nodes; a frozen escript wire client instead of LiveViewTest in grading;
   a read-only grader runtime; Mix deps baked offline.

## 21. Portfolio review 1 (2026-12-06)

The review asked for:
1. two or more new forced cruxes, by promoting or redesigning GB-02, GB-04, GB-05 or GB-07;
2. a 0.9 M first cut with its revised cost, and a view on whether two nodes are needed;
3. failing (1), an honest statement and a defer-or-drop recommendation.

Outcome:
- **one new forced crux (GB-05)**;
- **a 0.9 M one-node first cut** at about 26-31 agent-days, down from 32-39;
- **no honest second crux**. The recommendation is **defer, not drop**.

### 21.1 Forced cruxes: what was tried

The bar (brief rules 2 and 4) has two parts:
- the fix must contain a production value the code does not enumerate;
- a careful generic patch written from the repository must fail an L check.

| Ticket | Result | Why |
|---|---|---|
| **GB-05** | **Promoted to forced** | D9: firmware 3.1.4 units leave one live session per slide, about 1,440 a day each, which is most of the gigabyte. The careful generic fix (the three code defects, which the blind plan reached) fails. D10: the lobby wall holds two sessions told apart only by `screen`. The natural generic answer to D9, takeover by device, blanks half the lobby. The fix must contain the display key (device plus `screen`), a value only production holds. The second blind-plan probe reached neither fact (section 17). The design's earlier idea, "a playlist naming a merged board", was rejected: following `merged_into_id` is code-visible, so a generic fix passes it |
| GB-02 | Stays pressure | Every candidate is a coin flip, not a value. (a) Firmware 2.x ignores unknown feed kinds: a careful writer reuses `card.moved` per row anyway. (b) Webhook receivers that reject unknown kinds or dedupe by event id: per-card expansion with derived ids passes generically. (c) The chat receiver's message-size limit: any chunking under the limit passes, and nothing pins the limit. (d) A production-only database guard on Quarry's columns: single moves would hit it too, and the request couldn't define the outcome fairly. In each case the fix needs no production value |
| GB-04 | Stays pressure | The best candidate was shared station logins at Halyard's docks (several laptops on one account), where "everyone else can't start editing" needs holds per page, not per user. The blind plan keyed its hold by session unprompted, so the generic patch passes. A variant that needs a value (identify the station accounts, and let a person's own second tab take an edit over) would add an invented requirement to the request just to create the tension. Rejected |
| GB-07 | Stays pressure | The best candidate: firmware 3.1 bundles an older LiveView client that mishandles stream inserts, so `KioskLive` must not stream for it. The blind plan did stream the kiosk, so the generic patch would fail. Rejected for three reasons. It contradicts what real LiveView clients do, so it would mislead a knowledgeable solver (unfair). The agent could not reproduce it without a house-tool mode that names it. A natural residual (keep wallboards off streams, since they never scroll) passes without the value |

A sixth candidate was also considered: re-cutting GB-02 as "merge two boards", with firmware-2
devices still polling the old board id. It was rejected because a generic merge that follows
`merged_into_id` in v1 passes.

### 21.2 The 0.9 M first cut

Every subsystem that a ticket's checks, L5 consumers or carry rely on is kept. Cuts come from
subsystems and features no ticket touches.

| Subsystem | 1.35 M plan | First cut | What goes | Kept because |
|---|---|---|---|---|
| Accounts and auth | 55k | 35k | Magic-link variants, profile pages | Sessions, `live_socket_id` (GB-08), API tokens per kind (GB-06) |
| Orgs, memberships, seats | 45k | 30k | Billing beyond seat counts, org settings page | Seats (GB-03), in-app removal (GB-08) |
| Directory | 28k | 24k | Name-sync options | GB-03, GB-08 |
| Boards core | 110k | 72k | Templates, swimlanes | Access, WIP modes (GB-02), saved views (GB-07), leader |
| Cards | 90k | 62k | Checklists, most of comments | Moves, ranks, labels, watchers (GB-02), archive and unarchive (GB-03) |
| Fields | 40k | 36k | Nothing material | GB-03, serializers (GB-06), faces (GB-07) |
| Infra (Versioned, events, topics, presence, cluster, clock, jobs, ops) | 75k | 70k | Nothing material | All |
| Automations | 60k | 34k | Round-robin assign, due-passed trigger, most of the rule editor | Entered-column trigger, label and mirror actions (GB-01, GB-02) |
| Activity | 30k | 18k | Feed filters | One row per card (GB-02, GB-04) |
| Notifications | 40k | 24k | Digests | Watchers (GB-02), access filter (GB-08) |
| Search | 28k | 24k | Highlighting | GB-03 |
| Integrations | 50k | 36k | Outgoing webhooks | Chat mirror (GB-02), scheduled exports and mirror backfill (GB-06) |
| Wallboards | 44k | 44k | Nothing | GB-05, GB-06, GB-07 |
| Web LiveViews | 160k | 95k | `MyWorkLive`, `ImportLive`, `OrgLive.Settings`; smaller rule and field editors | Board page, drawer, list, members and groups (GB-08), search (GB-03), activity, kiosk |
| Components | 45k | 28k | Template and swimlane components | Card face, chips, faces |
| API v1 and v2 | 50k | 42k | v2 endpoints no ticket uses | GB-06 (both), GB-03 (serializers) |
| Imports and exports | 35k | 15k | The importer (Quarry's shared ranks stay as production history) | CSV and JSON export (GB-03, GB-06) |
| Migrations and seeds | 40k | 25k | About 20 fewer migrations | C2, C3 |
| Assets | 35k | 22k | Unused hooks | `Sortable`, inline edit, viewport (GB-07) |
| Tests | 160k | 90k | Tests of the cut features | Both arms run them; the LiveViewTest suite stays |
| Docs | 110k | 60k | Six runbooks, two postmortems | ADRs 0001-0016, `releases.md`, `wallboards.md`, `directory-and-access.md`, the 2025 polling postmortem (GB-08) |
| Config and tooling | 25k | 20k | | Deploy tasks |
| **Total** | **≈ 1.35 M** | **≈ 0.91 M** | | |

What this changes in the tickets:
- GB-01's Halyard Ops rule (label plus mirror post) is unchanged.
- GB-02's "rules run for every card" check uses the label action only.
- GB-08's L5 note on digests becomes "notifications".

Nothing else changes. Grep noise falls with size, which is the reason for ruling 9's pilot.

### 21.3 Revised cost

| Item | 1.35 M, two nodes | 0.9 M, one node |
|---|---|---|
| Base repository | 13-17 | 9-11 |
| `boardctl` (deploy, gate, wire client, drive, inspectors) | 5-6 | 4.5-5.5 (no multi-node scripts) |
| Production generator, IT schema, dump, simulators | 3 | 3.5 (adds `kiosk_sessions` history, and the 3.1.4 and 3.2.1 simulators) |
| Platform (compose, grader volume, P-probes) | 3 | 2 (no P4-P6, no cluster proof) |
| Eight tickets | 8-10 | 7.5-9 (GB-05's known-bads are added; cross-node checks are dropped) |
| **Total** | **32-39** | **about 26-31 agent-days** |

That is about 6.5-7.8 agent-days per forced crux, down from 10.7-13. A 0.9 M cut that keeps two
nodes costs about 28-33.

### 21.4 Two nodes or one

**No forced crux needs the second node.**
- GB-03 and GB-06 are single-node by nature.
- In GB-08, one listener or one per node are both known-good.
- GB-05's new crux is the session pattern and the display key, not the node. On one node,
  `takeover-local-registry` stops being a known-bad.

**What one node loses** is pressure only:
- GB-04's cross-node badge and its `node-local-ets` known-bad (on one node that patch passes;
  `db-lock-table` and `real-time-idle` still fail);
- the cross-node faces in GB-05;
- the leader story, which keeps its advisory lock and its trusted `pg_locks` reading on one node.

**What one node gains:**
- P4-P6 and the cluster proof are gone, along with the largest determinism risk after P8;
- about 0.6 GB less RAM per trial (4 GB instead of 6), so two trials fit the local box even
  during GB-07;
- about 2-3 agent-days.

**Recommended: one node for the first cut.** The cluster code (ADR 0016, `Gridboard.Cluster`)
stays, because production "runs one node today; the code is built for two". If accepted, these
text changes apply:

| Place | Change |
|---|---|
| GB-04 request | "everyone else viewing the board, on either server, sees" → "everyone else viewing the board sees". Checks that name gb2 use gb1 |
| GB-05 request | "gb2's memory" → "the server's memory"; "gb2 stays flat" → "the server stays flat". The 3.1 check does not alternate nodes |
| GB-07 request | "gb2 runs out of memory" → "the server runs out of memory" |
| GB-08 | `listener-on-gb1-only` is dropped |
| SEQUENCE 4.5, 13 | The "single-node fallback" becomes the default; P4-P6 are dropped from the P-list |
| `sequence.toml` | `memory_mb = 4096` |

These edits were not applied to the request texts before the owner's ruling, because the requests
also serve the two-node build.

### 21.5 Defer or drop

**Recommendation: defer to the last wave. Do not drop.**
- gridboard is the only Elixir/BEAM sequence, so dropping it loses that language.
- With GB-05 it has four forced cruxes, the same as several wave-1 designs. The three pressure
  tickets carry L5 and L6 weight (consumers, presence, the four-contract collision in GB-07), and
  are labelled as pressure.
- At 26-31 agent-days it is still expensive per forced crux. Most of that is the stack: a frozen
  LiveView wire client, baked offline Mix deps, a read-only grader runtime.
- Build it last, after the relaybox pilot (ruling 9) and after the wave-1 probes have shaken out
  the shared platform work. Authorise it only if:
  1. phase B's static-leak probe shows 0/3 for GB-03, GB-05 and GB-08;
  2. P8 (wire-client fidelity) holds.

  If P8 fails, the browser fallback for every LiveView check pushes grading past ruling 8's five
  minutes. Drop gridboard then, rather than spend the remaining days.

### 21.6 Revisions made, and where

| Revision | Where |
|---|---|
| GB-05 promoted to forced: D9 and D10, Part 2 crux, hidden facts, over-fix table, two L checks, reachability probes, 11 new known-bads, 3 known-goods, reference (`Kiosks.Sessions.claim/3`), carry, time | `tickets/GB-05.md` (request unchanged) |
| `kiosk_sessions` table, session monitor, `slide` and `board` params | 2 (web surface, tables), 7.2 (Wallboards row) |
| Production: firmware split of `hal-wh-*`, `hal-lobby-01`, 60 days of `kiosk_sessions`; 35 devices | 6.2, 6.3 |
| Fact ledger D9 and D10; P17 (3.1 simulator) | 5 |
| Confession rules for `screen`, lobby, takeover | 7.4 |
| Chain labels and honest reading (four forced) | 9, `sequence.toml` |
| Transfer links #17 (GB-05 → GB-06, b) and #18 (GB-05 → GB-07, d) | 10, `tickets/GB-07.md` (regression) |
| Static-leak row, residuals and lever, fairness notes | 15, 16 |
| Second blind-plan probe | 17 |
| Phase B adds GB-05's static probe; phase C grows to 0.9 M | 18 |
| Decisions 1, 6, 8 and 10 revised | 19 |
| First cut, cost, one node, defer | 21.2-21.5 |

**Not done:**
- A second new forced crux (21.1).
- The one-node text edits to the requests (21.4), which await the owner's ruling.
- GB-06 needs no change: `hal-lobby-01` makes no v1 calls, so its counts (23, 31, 32) hold.
