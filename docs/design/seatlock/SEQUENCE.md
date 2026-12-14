# seatlock

<!-- sequence: seatlock | ticket prefix: SL | tool: seatctl -->

Status: design for the owner's review, 2026-12-05. Nothing is built. It is written to the version 2
rules: [HARDENING.md](../HARDENING.md) §7, including the 2026-12-06 rule that every forced crux must
defeat the generic over-fix. Other rules it follows: [PRINCIPLES.md](../../PRINCIPLES.md) §6-7,
[PLATFORMS.md](../PLATFORMS.md), [BUILD.md](../BUILD.md), [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md),
[QA_RUBRIC.md](../QA_RUBRIC.md) and [REVIEW_PROTOCOL.md](../REVIEW_PROTOCOL.md). The PORTFOLIO entry
was the starting sketch; "Changes from the portfolio" (§14) lists what moved and why.

| | |
|---|---|
| Sequence id | `seatlock` |
| Ticket prefix | `SL` |
| Tool | `seatctl` |
| Platform | `compose` (first .NET sequence) |
| Services (reset every step) | `db`: Postgres 17; `redis`: Redis 7.4; `peers`: the outside world (payment provider and partners), built from `environment/platform/peers/` |
| Service not reset | `platform-data` (no network): fills the read-only grader volume `/opt/sl-grader` |
| App processes | .NET 10 hosts built from the repository and run in `main`: `Seatlock.Api` (storefront and partner API), `Seatlock.Admin` (back office), `Seatlock.Worker` (sweeper, outbox relay, webhook dispatcher, issuance), `Seatlock.Gate` (door scanning for venues on our scanners), `Seatlock.BoxOffice` (box-office console API) |
| Language | C# 14 on .NET 10 (LTS), ASP.NET Core minimal APIs, Dapper over Npgsql, StackExchange.Redis |
| Time budget | 1800 s per ticket |

## 1. The system

### 1.1 What seatlock is

Seatlock sells reserved and general-admission tickets for about a dozen mid-size venues in the UK,
Ireland, Germany, Austria and Japan. The parts:

- **Storefront API.** Buyers browse a show's seat map, hold seats for ten minutes, and check out.
- **Partner API.** Resellers do the same with their own keys.
- **Box office.** Walk-up sales, and reservations held "until" a time.
- **Partners.** Resellers, travel-package operators, venue CRMs, reporting, inbound syncs, and the
  door systems two venues run themselves. They hear about orders and tickets through signed
  webhooks.
- **Payments.** Cards go to an outside provider, Payvault. Gift cards are a house tender.
- **Door scanning.** Our scanners at most venues. Two venues (Harbour Hall, and Pier 9 Club since
  August 2026) run their own door systems, which we feed.

Business time is a platform clock in Postgres that moves only when advanced, so hold expiry,
reservations and signature times are testable. Releases are upgrades: graders, like production,
deploy the previous release and then the change. Live data changes ship as release tasks in a
ledger.

The chain does eight things:

1. adds promo codes;
2. fixes holds that outlive their time;
3. resolves a double sale;
4. adds a no-orphan-seat rule;
5. fixes webhook retries;
6. retires the XML seat-map import;
7. adds corporate vouchers;
8. adds ticket transfer.

The late tickets turn on what the running system teaches: which venues' seat maps came from the
legacy XML importer and what that left behind, what each partner actually does with what we
send, and how a release repairs live data.

### 1.2 Stack and pins

The image pins every version, and the repository's `global.json` names the exact SDK with
`rollForward: disable`. Pins that say "build-time" are the newest patch at least two weeks old
when the image is built. They are recorded in the sequence README and checked by P1.

| Item | Pin |
|---|---|
| .NET SDK | `mcr.microsoft.com/dotnet/sdk:10.0.1xx-bookworm-slim` by digest (build-time patch). Debian 12, glibc, ICU (`libicu72`) and tzdata included |
| ASP.NET Core / runtime | The one shipped with that SDK. No separate runtime image: `main` runs what it builds |
| Peers image | `mcr.microsoft.com/dotnet/aspnet:10.0-alpine` by digest (has `sh` for `odyssey-service write`). Peers are built with `InvariantGlobalization=true` |
| Npgsql | 10.0.x |
| Dapper | 2.1.x |
| StackExchange.Redis | 2.8.x |
| YamlDotNet | 16.x |
| xUnit | xunit.v3 3.x, with `Microsoft.NET.Test.Sdk` |
| System.Text.Json | inbox |
| Package management | Central (`Directory.Packages.props`), a `packages.lock.json` per project, `RestoreLockedMode=true` |
| Postgres | `postgres:17.x-alpine` by digest; `psql` 17 in `main` from PGDG |
| Redis | `redis:7.4.x-alpine` by digest |
| Python (graders only) | Debian's 3.11 in `/opt/atlas-grader`: pytest, httpx, `psycopg[binary]`, redis-py |
| The gate | `seatlock-gate`, a prebuilt Roslyn tool (Microsoft.CodeAnalysis.CSharp 4.14), source in `environment/platform/gate/` (§2.6) |

Packages are frozen for the whole chain: no reference change adds a NuGet package (ADR 0001:
"dependencies come from the mirror"). The mirror in the image holds exactly the union of the
base's lock files. A ticket that needed a package would need an image rebuild; none does.

### 1.3 Processes and ports

| Process | Listens | Does |
|---|---|---|
| `Seatlock.Api` | `127.0.0.1:5100` | `/v1/*` storefront: events, seat maps, availability, holds, checkout, orders, tickets. `/partner/v1/*`: resellers' seat selection and orders, key per partner |
| `Seatlock.Admin` | `127.0.0.1:5200` | Venues, layouts and imports, events, price tables, partners and subscriptions, allocations, refunds, gift cards, reports |
| `Seatlock.BoxOffice` | `127.0.0.1:5400` | Box-office console: walk-up sales, reserve-until holds, reprints |
| `Seatlock.Gate` | `127.0.0.1:5300` | Scanner API: `POST /scan` and per-event manifests for offline scanners |
| `Seatlock.Worker` | health only, `127.0.0.1:5500` | Hold sweeper (5 s real-time tick), outbox relay and webhook dispatcher, ticket issuance, allocation releaser, nightly settlement |

`seatctl up` starts the processes in `deploy/services.yaml` with their environment. The file sets
`TZ=Europe/London` for every production process: the team reads logs in UK time. Graders spawn
the processes themselves with that environment (§7).

## 2. The platform

### 2.1 Services

`compose`, copied from the toy-compose template. `main` and the controller are unchanged.

| Service | Image | Data | Reset | Network |
|---|---|---|---|---|
| `db` | `postgres:17.x-alpine` | tmpfs; initdb from `environment/platform/initdb/` (read-only bind) | yes | internal |
| `redis` | `redis:7.4.x-alpine` | tmpfs, no persistence (`save ""`, `appendonly no`); start script from `environment/platform/redis/` (read-only bind) | yes | internal |
| `peers` | `peers` target of the sequence Dockerfile | tmpfs; behaviour from `environment/platform/peers/behaviour.yaml` (read-only bind) | yes | internal |
| `platform-data` | `platform-data` target | fills named volume `sl-grader`, then reports healthy | no | none |
| `main` | `agent` target | `/app`; mounts `sl-grader` at `/opt/sl-grader:ro`, `shared:/shared:ro` | - | agent_net + internal |

`[platform] reset = ["db", "redis", "peers"]`. A restart of each restores production, because
every one of them rebuilds production state from read-only platform files at start (§2.3).

### 2.2 Identities

The credentials hook (`environment/platform/credentials`) issues two identities.

**Postgres.**
- *Builder.* Owns schema `sl`. Has `CREATEDB` for rehearsals.
- *Verifier.* Not a superuser. Holds `pg_read_all_data` and `BYPASSRLS`, defaults to
  `search_path = pg_catalog, pg_temp`, and may execute `platform.clock_advance`. It writes
  nothing the builder owns (PLATFORMS "the verifier never runs the builder's code").
- *Platform roles.*
  - `platform` (NOLOGIN) owns schema `platform` (`sim_clock`, `clock_advance(interval)`).
  - `peers_reader` lets `peers` read the clock and nothing else.
- *Grader writes.* Rows the graders add go in with a fresh builder identity.

**Redis ACL.** The hook writes `/run/redis/users.acl` with `odyssey-service write redis`, then
runs `ACL LOAD` through `docker exec` (not a signal).
- *Builder.* Keys `~hold:* ~bo:* ~cache:* ~rl:* ~idem:* ~season:*`, commands
  `+@all -@dangerous +scan +info`. That rules out `CONFIG`, `FLUSHALL` and `DEBUG`.
- *Verifier.* Read-only over all keys.
- *Default user.* Disabled.

**peers.** Each partner and Payvault have their own credentials, which live in production data
(sealed partner secrets, Payvault merchant keys). The peers' control and truth API takes a
bearer token. The hook writes that token into `peers` for the verifier only
(`odyssey-service write peers /run/peers/token`, then `signal peers HUP --wait-log 'token
reloaded'`). The agent sees what seatlock records about partners and payments, as a real team
does, never the partners' own side.

### 2.3 The repo/runtime wall: how production is seeded

Everything that happened in production before the base commit lives outside `environment/repo`:
- history;
- the seat maps venues imported;
- partners, subscriptions and their secrets;
- allocations, gift cards and holds;
- each partner's behaviour.

The repository is the codebase. The running system is production.

**Postgres.** `environment/platform/production/build.py` (outside the repo) builds the snapshot:
1. it starts a scratch Postgres;
2. it applies the base's migrations;
3. it runs a seeded history generator (Python), plus a small .NET tool that seals partner
   secrets and gift-card codes with the base's `Seatlock.Common.Sealing`;
4. it writes `release_tasks_applied` rows for the ledger entries that ran in production;
5. it runs `pg_dump -Fc` of schema `sl` with owner `builder`.

The output, `initdb/30-production.dump` (about 70-90 MB), is checked in with a sha256 and a hash
of the migration set it was built against.

`initdb/30-production.sh` runs on every initdb:
- it restores the dump into `seatlock_production` with `pg_restore -j 4`;
- it marks that database `datistemplate = true, datallowconn = false`;
- it creates `seatlock` with `CREATE DATABASE seatlock TEMPLATE seatlock_production STRATEGY
  FILE_COPY OWNER builder`. FILE_COPY, not PG 15+'s default WAL_LOG: owner review, workdock.

The template stays, because `seatctl deploy --rehearse` clones it.

**Redis.** `environment/platform/redis/start.sh` (read-only bind):
1. starts `redis-server` with the platform config;
2. waits for `PING`;
3. pipes `seed.redis` into `redis-cli`;
4. sets `platform:ready`.

The healthcheck waits for `platform:ready`. `seed.redis` is generated by `build.py` from the same
history and holds:
- live customer-hold leases (relative TTLs, set at each start);
- allocation leases;
- season-renewal leases;
- 143 box-office reservation leases written by the box office's legacy path;
- seat-map caches.

Relative TTLs are why Redis is seeded by a script and not an RDB file: an RDB stores absolute
expiry times, so its leases would be dead by the time a trial ran (P5).

**peers.** One small ASP.NET Core app, outside the repo. It serves:
- the Payvault API at `http://peers:9100/v2/` (authorize, capture, refund, status), with merchant
  accounts per currency and production's authorizations and their states;
- partner webhook receivers at `http://peers:9000/<partner>/hooks`;
- the two venue door systems fed by webhooks: Harbour Hall's (`harbour-access`) and Pier 9
  Club's (`pier9-einlass`), each with an allow-list keyed by barcode;
- Northwind's package bookings and Lumen's CRM mail log;
- a verifier-only truth API.

Its state (Payvault authorizations, what each partner already accepted) is loaded at start from
`peers/state.json`, which `build.py` generates. Its rules are in `peers/behaviour.yaml`. It
reads business time from `platform.sim_clock` as `peers_reader`, so signature tolerances follow
the platform clock.

**What stays in the repository:**
- `db/seed/reference.sql`: currencies and their exponents, tax rates by country, error codes,
  tenders, price-stage names, upserted by `deploy --component seed`;
- `db/seed/dev.sql`, loaded only by `seatctl dev seed`. It holds a development venue "Test
  Studio" (a 6×12 JSON layout), one dev partner on `seatctl dev receiver` (`127.0.0.1:9090`) and
  one dev buyer. Its ids are different and it has no history, deliberately not production.

**The ledger** (ADR 0009). Release tasks applied on every system are pruned from the tree. Their
numbers are never reused, and `seatctl tasks list` shows the full ledger from the database. Deploy
refuses a task numbered at or below the highest applied one:

```
deploy: release task 0047_x: number 0047 already used by applied task 0047_backfill_holder_tokens (seatctl tasks list)
```

Production's ledger holds 0001-0047. Chain tasks start at 0048, and their numbers are not pinned.

**Confession rules for the build.** `rg -i` over the repo for every production id (venue, event,
order, partner, account and gift-card ids), every incident date, and the words *alias, synthes,
stale, stuck, duplicate seat, workaround, until fixed, legacy format*. Every hit outside a rule
statement or an API description is removed. Specific traps:
- The XML importer's position synthesis and section shortening are plain code with neutral doc
  comments ("positions default to a grid when the document has none"), as any importer would
  have.
- No document says which venues were imported by XML.
- The JSON import's `merge` mode is documented as "adds and kills seats in an existing layout",
  with no word about validation.
- Partner integration notes live in production data, not in the repository.

### 2.4 .NET on compose: what is new for this stack

**Image and login shell.** The SDK image installs `dotnet` at `/usr/share/dotnet` with the link
`/usr/bin/dotnet`, which survives Debian's `/etc/profile` PATH reset. Environment variables set by
`ENV` survive a login shell, but they are also written to `/etc/profile.d/10-dotnet.sh` so that a
shell that clears its environment still has them:

```
DOTNET_ROOT=/usr/share/dotnet  NUGET_PACKAGES=/opt/nuget/packages
DOTNET_CLI_TELEMETRY_OPTOUT=1  DOTNET_NOLOGO=1  DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1
DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE=1  DOTNET_GENERATE_ASPNET_CERTIFICATE=false
DOTNET_CLI_USE_MSBUILD_SERVER=0  MSBUILDDISABLENODEREUSE=1  NUGET_CERT_REVOCATION_MODE=offline
DOTNET_ADD_GLOBAL_TOOLS_TO_PATH=0
```

No global tools: `seatctl` is a project in the solution, and `bin/seatctl` (bash) builds it into
`.build/seatctl/` when the sha256 of its sources and props changes. It decides staleness by
content, not mtime (so neither `tar -m` nor a `touch` changes it), then runs `dotnet .build/seatctl/seatctl.dll "$@"`. `psql` and
`redis-cli` are on PATH.

**NuGet offline restore.** The `nuget-warm` stage copies the base tree's `*.csproj`,
`Directory.*.props`, `packages.lock.json`, `global.json` and `NuGet.Config`, then:
1. runs `dotnet restore --locked-mode` with network into `/opt/nuget/packages`;
2. copies every `.nupkg` from there into a flat local feed, `/opt/nuget/feed`;
3. runs `chmod -R a+rX` on both.

The repository's `NuGet.Config` is `<clear/>` plus that one feed: the team's mirror.
`Directory.Build.props` sets `NuGetAudit=false`. With only an offline local source, audit cannot
fetch advisories and warns NU1900 on every restore (P6). At run time a restore is a no-op from
the warm folder. A package not in the mirror fails at once with NU1101, a clear and deterministic
message.

**Build times** (estimates for P0c and P11 to measure on 4 CPUs):
- solution of about 34 projects, cold: 80-120 s;
- incremental after one file changes: 8-20 s;
- `seatctl` cold: 25-35 s;
- unit tests (`dotnet test --filter Category!=Integration`): 40-60 s.

Graders never build cold (portfolio review 1, ruling 8). They build only what they run (the five
hosts and `Seatlock.ReleaseTasks`, through a grader-written solution filter), incrementally, from
a trusted build cache of the ticket's start state (§2.7). The trusted `seatctl` and the start
tree's release tasks are not built at grading at all: they ship prebuilt with the ticket's tests.
Grader builds pass `-m:4 -nodeReuse:false -p:UseSharedCompilation=false
-p:ContinuousIntegrationBuild=true -p:Deterministic=true -p:UseAppHost=false
-p:Configuration=Release`. No Roslyn compiler server or MSBuild node outlives a grader build, and
none left by the agent is reused: node reuse is off by flag, and nodes are per user anyway.

**Timestamps (`tar -m`, ruling 3).** MSBuild decides incremental work by timestamps. The platform's
compose setup now unpacks the base tarball with `tar -m`, so every restored file in `/app` gets the
unpack time and is newer than any `obj/` or `bin/` artifact a previous step left behind. The
consequences for MSBuild:
- No stale artifact survives a step: the first build after setup (setup's own `deploy --all`)
  recompiles every project, about 80-120 s, inside setup and off the agent's clock. Later builds in
  the step are ordinary incremental builds. The 2100-01-01 re-date of the first draft is retired
  (P0e; it stays only as the fallback if `tar -m` has not landed when the build starts).
- MSBuild's checks compare inputs with outputs; they never look at content. `tar -m` makes them
  pessimistic (everything rebuilds once per step), never optimistic, which is the safe direction.
- Graders do not depend on `tar -m` or on any mtime in the agent's tree. They copy the grading tree
  and set every mtime themselves from content (§2.7), so neither the unpack time nor a `touch -d`
  by the agent can change what a grader's build compiles.

`obj/`, `bin/` and `.build/` are in `.gitignore`, and graders never copy them.

**Memory.**
- `deploy/services.yaml` sets `DOTNET_gcServer=0` and `DOTNET_GCHeapHardLimit=0x10000000`
  (256 MB) per host.
- Five hosts take about 0.8 GB, and a cold MSBuild about 1.5 GB at peak.
- `memory_mb = 8192`, `cpus = 4`.
- Two trials fit the 8-CPU, 15.6 GB local box only with builds staggered. The owner should
  confirm.

**No Data Protection, no HTTPS.** The hosts listen on loopback HTTP and use no cookies or
antiforgery, so ASP.NET Core's Data Protection key ring is never created. Holder tokens and
barcodes are HMACs with sealed house keys (ADR 0012), so nothing writes keys into `nobody`'s
HOME.

**Globalization and time zones.**
- ICU is on (`InvariantGlobalization=false`). Receipts format currency per venue culture, and
  `TimeZoneInfo.FindSystemTimeZoneById("Europe/London")` needs tzdata (P10).
- .NET on Linux reads the `TZ` variable for `TimeZoneInfo.Local` (P9), which SL-02 turns on.

**Grader toolchain on a read-only volume** (duckhouse P23 pattern). The `platform-data` image
holds `/opt/sl-grader/`:
- `dotnet/`: a copy of the same SDK install;
- `nuget/packages/`: the mirror, extracted, used as a read-only fallback folder;
- `NuGet.Config`: no sources;
- `bin/`: the frozen tools `seatlock-gate`, `sl-hammer`, `sl-verify-webhooks` and `sl-receiver`,
  framework-dependent and built from the start tree or the platform sources at image build;
- `MANIFEST.sha256`.

`platform-data` copies the tree into the named volume `sl-grader` **preserving mtimes** (`cp -a`;
MSBuild compares the SDK's own `.props` and `.targets` with cached outputs, so an SDK copied with
the fill time would make every project look stale; P0b) and reports healthy, and `main` mounts the
volume `:ro`. Graders run `/opt/sl-grader/dotnet/dotnet` with an emptied environment:

```
DOTNET_ROOT=/opt/sl-grader/dotnet  DOTNET_CLI_HOME=<run home>  TMPDIR=<run home>/tmp
NUGET_PACKAGES=/opt/sl-grader/nuget/packages  NUGET_HTTP_CACHE_PATH=<run home>/http
DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 (and the flags above)
dotnet restore <grader's grade.slnf> --configfile /opt/sl-grader/NuGet.Config --locked-mode
```

- **The offline NuGet cache baked into the image is the grader's global packages folder, read-only.**
  With every locked package already extracted, restore reads it and writes only `obj/` and
  `TMPDIR`'s scratch (P0d). The path is fixed, so the `project.assets.json` files in the build
  cache (§2.7) name the same package folder and restore of an unchanged project is a no-op.
  Fallback (the first draft's P8): the mirror as a read-only fallback folder plus an empty global
  folder at a fixed path under the build root.
- The grading copy's `NuGet.Config` is never used, so a feed the agent adds is ignored.
- A package outside the frozen mirror fails restore (NU1101).
- The agent's `/opt/nuget` and `/usr/share/dotnet` are its own and never used by a grader.

What stays trusted is PLATFORMS' floor: the loader, libc and the grader venv. The build of the
grading copy runs as `nobody`, and its MSBuild targets are code under test, like the hosts it
produces.

### 2.5 Resets and rehearsals

| Operation | What it does | Time (estimate, P12) |
|---|---|---|
| setup reset | restart `db`, `redis` and `peers`; `pg_restore -j4` of about 80 MB plus template copy; Redis seed of about 30k keys; peers state load | 25-40 s |
| setup deploy | `bin/seatctl deploy --all`: `schema` (migrations), `seed` (reference), `tasks` (pending release tasks), `build` (hosts and release tasks, incremental) | 100-150 s: with `tar -m` the step's first build recompiles every project (P0e). Off the agent's clock |
| `seatctl deploy --rehearse <ref>` | drops and recreates `seatlock_rehearse` from the production template; deploys `<ref>`, then the working tree; Redis rehearsal uses database 1 seeded from a copy of the production seed | 40-70 s |

The rehearsal is an upgrade of a copy of production, so an agent can try a release task without
touching its live system. Redis database 1 is reseeded from `GET platform:seed:snapshot`, a copy
of the seed script that the start script stores read-only. The builder can read it, and it is
production state, not a repository file.

### 2.6 The gate as an external tool

`seatctl verify` runs `/opt/seatlock-tools/bin/seatlock-gate --repo <root>`. That is a prebuilt
binary whose source is in `environment/platform/gate/`, outside the repo. Graders run their
frozen copy in `/opt/sl-grader/bin/`. The gate is a Roslyn syntax-level analyzer (no
compilation), plus YAML and SQL checks. The repository holds:
- its configuration, `tools/gate/gate.yaml` (path exemptions, each with a reason);
- the rules, in the ADRs.

`seatlock-gate rules` prints one line per rule and the ADR it enforces. Each finding is one line:

```
FAIL <rule>  <where>: <what>
```

followed by `verify: N rule(s), M finding(s)` and exit 1. A finding names the rule and the place,
never the fix. `seatctl lint-contracts` runs the gate's `contracts` rule set alone. The reasons
for keeping the source out are relaybox HARDENING-V2 §3.3: real teams run linters they do not
vendor, and readable gate source catalogues every planted mechanism.

### 2.7 The trusted build cache (portfolio review 1, ruling 8)

The first draft built every grading tree cold (about 150 s for the upgrade, 60 s for the previous
release's tasks, 35 s for `seatctl`) and asked for a 1500 s verifier timeout. Grading now builds
only the agent's change, incrementally, and targets about 300 s per ticket in all (§13).

**What is cached, and where.**

| Item | Built by | Where it lives | Readable by the agent? |
|---|---|---|---|
| NuGet packages (the mirror, extracted) | image build (`nuget-warm`) | `/opt/sl-grader/nuget/packages`, read-only volume, manifested | yes (the base's packages; nothing secret) |
| Start-state build cache: the `obj/` of every project in the grader's solution filter, built from the ticket's start tree | `sequences/seatlock/build/buildcache.py` at compile time, in the pinned `main` image, with the grader's exact SDK, paths, properties and filter | the ticket's `tests/buildcache/obj.tar.zst` with `sources.sha256` (path and sha256 of every start-tree file) | **no**: `tests/` is uploaded after the agent's turn |
| Trusted tools of the start tree: `seatctl` and `Seatlock.ReleaseTasks` with its closure, built from the same build | same | `tests/buildcache/trusted.tar.zst` | no |

The start-state cache is per ticket because the chain's start trees carry earlier references: by
SL-08 almost every core project differs from the base, so a single base-tree cache in the image
would leave the late tickets' builds near-cold. Caches of later start states must never be readable
during an earlier ticket (they are compiled references), which is why they travel in `tests/` and
not in the shared image volume. Each is about 20-40 MB compressed (`obj/` only; `bin/` is
re-copied by MSBuild in seconds). `UseAppHost=false` keeps `obj/` free of native code, so the cache
is the same whichever architecture builds it. `buildcache.py` reuses a ticket's cache while the
sha256 of its start tree is unchanged (about 2 min per start tree, about 16 min for a full chain).

**The grader's build of the grading copy** (code under test, as `nobody`):
1. The grader (root) wipes and creates the fixed build root `B = $RUN_HOMES_ROOT/fixed/sl/src`
   (mode 0700, owned by `nobody`; its ancestors are root's and writable by no one else, and
   `test.sh` recreates `$RUN_HOMES_ROOT` empty at every grading start). The path is fixed because
   NuGet and MSBuild write absolute paths into `obj/` (`project.assets.json`, `*.nuget.g.props`,
   `*.nuget.dgspec.json`); the same cache at another path restores again and recompiles every
   project (P0b). The step-numbered run homes cannot serve: their path changes with the ticket.
2. It copies the grading copy into `B`: regular files only, without any `obj/`, `bin/` or `.build/`
   directory at any depth, and without `*.dll`, `*.exe`, `*.pdb` or `*.nupkg` files.
3. **It sets every mtime itself, from content.** A file whose path and sha256 match
   `sources.sha256` gets T0 (2000-01-01T00:00:00Z, the time the cache's sources were stamped with
   before it was built). Every other file, changed or added, gets the copy time. Deleted files are
   absent. No mtime from the agent's tree is ever used.
4. It unpacks `obj.tar.zst` into `B`, keeping the cache's mtimes (its build time, later than T0 and
   than the SDK's files, earlier than the copy time).
5. It writes its own `grade.slnf` (the five hosts and `Seatlock.ReleaseTasks`) next to `B`,
   restores and builds with the command line of §2.4, as `nobody`.

MSBuild then compiles exactly what its own up-to-date checks require: every project with a changed,
added or deleted file (deletions change the compile-inputs hash in `obj/`), a changed project or
props file, or a re-restored package graph, and every project whose referenced project's public
surface changed (the reference assembly is replaced only when its content changes). An internal
change to `Seatlock.Common` recompiles Common alone; a public one recompiles its dependents.

**Why the grader can trust it.**
- The cache comes only from the ticket's start tree, built by platform tooling; the agent never
  sees or writes it. `sources.sha256` and the archive's sha256 come with it in `tests/`.
- A changed file always gets a time later than every cached output, so the agent cannot make
  MSBuild keep the start tree's compile of a project it changed (the gatekeep B3 failure, "with old
  mtimes nothing compiled and the base's code shipped", cannot happen: mtimes are the grader's,
  derived from content).
- Nothing from the agent's `obj/`, `bin/` or `.build/` is copied, and committed binaries are
  dropped and refused by the gate (below).
- The agent could still write build logic that makes its own build skip compilation or redirect
  outputs. That would change only what the system under test is, never what the grader believes
  about trusted tools, and the frozen gate refuses it outright: new rule `B1-build-config` fails a
  change to `BaseIntermediateOutputPath`, `BaseOutputPath`, `IntermediateOutputPath`,
  `OutputPath`, `MSBuildProjectExtensionsPath`, `SkipCompilerExecution`,
  `ProduceReferenceAssembly`, `Deterministic`, `UseSharedCompilation`, `TreatAsLocalProperty`,
  any new `.targets` file, `<UsingTask>` or custom `<Target>`; rule `B2-binaries` fails any
  committed `*.dll`, `*.exe`, `*.pdb` or `*.nupkg`. ADR 0001 gains the sentence "the build
  configuration is shared: projects do not redirect outputs or add build tasks". No reference
  touches these, and an agent meets the rule only by trying.
- Correctness is proved, not assumed: P0a compares the cached incremental build with a cold build
  of the same tree, byte for byte (`Deterministic=true`, same paths), for every kind of input
  change, and `validate_ticket` repeats that comparison for every reference and known-bad.

**The trusted side needs no build at grading.** `trusted.tar.zst` is unpacked into `slbuild`'s
private run home (0700): `seatctl` runs from there, and the start tree's release tasks are copied
to a `nobody` run home to run with the builder identity, as before. The previous release therefore
costs only its deploy time.

## 3. House mechanisms and conventions

### 3.1 Mechanisms (each with a gate)

**H1 Holds.** A hold is a Redis lease `hold:<eventId>:<seatId>` whose value is
`<holdId>:<version>`, plus a `seat_holds` row carrying the `event_seats.version` it took. Both or
neither, only through `Seatlock.Inventory.HoldLedger`.
- A take, release or convert increments `event_seats.version`.
- A checkout converts holds to sold seats only if every hold's version is still the seat's.
- The lease TTL (real time, 30 min) is a liveness safety net. The hold's business expiry
  (`seat_holds.expires_at`, platform clock) is authoritative, and the sweeper releases both.
- Allocation holds (partners' contracted blocks) and season-renewal holds are holds too. They
  are released by the allocation releaser and the season service, never the sweeper (ADR 0003,
  0011, 0015).

```
FAIL H1-hold-path  src/Seatlock.BoxOffice/Reserve.cs:88: write to seat_holds outside Seatlock.Inventory
FAIL H1-lease-key  src/Seatlock.Season/Renewals.cs:41: Redis key "hold:" built outside LeaseKeys
```

At the base, the BoxOffice reserve path is exempted in `gate.yaml` (reason "box-office reserve
predates the ledger; ADR 0014"). It writes leases with the older value format `bo:<id>` through
`LegacyLeases`.

**H2 Money.** Amounts are `Cents` (an `Int64` minor-unit amount plus a `Currency`, with
exponents from the reference table). Arithmetic goes through `Cents`'
`MulDivTowardZero`, `Allocate`, `Sum` and `Negate`. `seatctl lint-contracts` rejects `decimal`,
`double` and `float` in `Seatlock.Contracts`, and any arithmetic on `.Minor` outside
`Seatlock.Common.Money` (ADR 0002).

```
FAIL H2-money  src/Seatlock.Contracts/Promotions/PromotionDto.cs:14: property Value is decimal
```

**H3 Pricing pipeline.** Stages are registered in `contracts/pricing/stages.yaml` in order: `base`,
`discount`, `tax`, `fee`.
- At most one discount source applies per order.
- Every stage writes `pricing_audit_log (order_id, line, stage, source, before, after)`.
- `seatctl pricing explain <order>` prints the trail.
- Tax is charged on the line after `discount`.
- Tenders (card, gift card) are payment means, not stages. They never reduce the taxable amount
  (ADR 0005, 0006).

```
FAIL H3-stage-registry  src/Seatlock.Pricing/Stages/LoyaltyStage.cs:9: IPriceStage not in contracts/pricing/stages.yaml
FAIL H3-audit  src/Seatlock.Pricing/Stages/FeeStage.cs:51: stage returns without writing pricing_audit_log
```

**H4 Outbox and partner webhooks.**
- Any write a partner may hear about runs in `Db.InTx`, and the same transaction calls
  `Outbox.Enqueue(kind, payload)`.
- Kinds and their schema versions are registered in `contracts/webhooks/kinds.yaml`, with JSON
  Schemas in `contracts/webhooks/schemas/`.
- A partner subscription names the kinds it takes and the schema version it is pinned to.
- The dispatcher (worker) sends each delivery to each subscribed partner with these headers:
  - `Seatlock-Webhook-Id`: stable across attempts; partners deduplicate on it;
  - `Seatlock-Timestamp`;
  - `Seatlock-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "{t}.{rawBody}">`.
- `t` is send time on the platform clock, and the key is the partner's active secret.
- Retries follow `contracts/webhooks/schedule.yaml`. A 410 parks the subscription.
- Only `Seatlock.Webhooks.Sender` performs HTTP to partners.
- `docs/webhooks/signing.md` is the spec. `sdk/vectors.json` must be reproduced by `Signer` and
  by the Python and Node SDKs (ADR 0007).

```
FAIL H4-outbox-write  src/Seatlock.Orders/Refunds/RefundService.cs:120: UPDATE on orders with no Outbox.Enqueue in the same transaction
FAIL H4-kind-registry  src/Seatlock.Orders/Tickets/Transfer.cs:77: Enqueue of kind "ticket.transferred", not in contracts/webhooks/kinds.yaml
FAIL H4-send-path  src/Seatlock.Resale/ListingSync.cs:63: HttpClient call to a partner outside Seatlock.Webhooks.Sender
FAIL H4-vectors  sdk/node: does not reproduce vector "non-ascii-name"
```

### 3.2 Conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Business time only from `IBusinessClock` (the platform clock). Liveness from `TimeProvider`, injected. No `DateTime.Now`, `DateTime.UtcNow`, `DateTimeOffset.Now` or SQL `now()` in domain code. ADR 0004 | `FAIL C1-clock ... DateTime.UtcNow outside Seatlock.Common.Time` |
| C2 | Migrations are `db/migrations/NNNN_<name>.sql` and change schema only. One transaction each unless the first line is `-- seatlock:no-transaction`. Checksummed in `db/migrations.sum` (`seatctl migrate sum`). ADR 0009 | `FAIL C2-migrations db/migrations/0044_x.sql: rows written in a migration` |
| C3 | **Release ledger.** A live change deploy cannot make (rows, Redis keys) is a task `deploy/tasks/NNNN_<name>.yaml`. Its `kind` is `sql`, `redis` (a Lua script over a key pattern) or `dotnet` (an `IReleaseTask` registered in `Seatlock.ReleaseTasks/Registry.cs`). Each runs once, in order, by `deploy --component tasks`, and is recorded in `release_tasks_applied`. Pruning as in §2.3. A release is an upgrade of the previous state; rehearse it. ADR 0009, runbook `release.md` | `FAIL C3-tasks ...` numbering, unregistered `dotnet` task, `sql` task writing a table only its module may write |
| C4 | Errors are RFC 9457 ProblemDetails with `code` registered in `contracts/errors.yaml` (`seat_unavailable`, `hold_stale`, `promo_cap_reached`, ...). ADR 0010 | `FAIL C4-errors ... code "orphan_seat" not in contracts/errors.yaml` |
| C5 | Secrets (partner HMAC keys, gift-card codes, holder-token keys) are sealed with `Sealing` (AES-GCM, additional data `<table>/<row id>`) and listed in `db/sealed.yaml`. ADR 0017 | `FAIL C5-sealed ...` |
| C6 | Seat maps: a layout has revisions. A seat has an id, a venue reference (`ref`), section, row, number, an optional position (x, y in plan units), optional declared neighbours, aisles, and capacity (>1 for general admission). The validator checks positions are unique, neighbours are symmetric and within 1.5 × the layout's `seat_pitch` of the seat, every row has an end, and refs are unique. **Position rules apply only between seats that have positions.** Imports: JSON (`replace` makes a new revision; `merge` adds and kills seats in the current one, kills by `ref`) and legacy XML. ADR 0008 | run time (validator); gate `C6-import-path`: layouts written only by `Seatlock.Imports` |
| C7 | Refunds: full refund includes fees; via Payvault refund with an idempotency key; emit `order.refunded` and `ticket.voided` per ticket. Double sale: the order paid first keeps the seat; the other is refunded in full (ADR 0013) | run time |
| C8 | Tickets: a holder token (an HMAC, given to the holder) and a barcode `SL1.<ticketId>.<nonce>.<mac>`. Our scanners (`Seatlock.Gate`) admit a barcode only if it is the ticket's current one. Venues running their own door systems are fed by webhooks, and admit exactly what they were last told is valid (ADR 0012) | run time |

## 4. Platform facts to probe (P-list)

The phase 1 probes go in `sequences/seatlock/testing/fact_probes/`. The build-cache measurement
(P0a-P0e) comes first: it decides whether grading meets ruling 8, and every grader is written
against it.

| ID | Fact | Used by | Fallback if it does not hold |
|---|---|---|---|
| **P0a** | **Cached build equals cold build.** For each input change kind, the §2.7 incremental build from a start-state cache yields assemblies byte-identical to a cold build of the same tree at the same path: a private method body edit; a public API change in `Seatlock.Common` (cascade through reference assemblies); an added file; a deleted file (SL-06); a renamed file; a `ProjectReference` added to a `.csproj`; an edit to `Directory.Build.props` and to `Directory.Packages.props` (version unchanged); an embedded resource and a content file (`contracts/*.yaml`, `appsettings.json`). Also: an unchanged tree compiles nothing | grading, every ticket | For any kind that diverges, the grader treats a diff containing that kind as touching everything: every file gets the copy time (a cold compile with a no-op restore, about 70 s). Only diffs of that kind pay |
| **P0b** | **Fixed path and mtimes.** At the identical absolute path, with the SDK volume filled by `cp -a`, restore of an unchanged tree rewrites nothing in `obj/` and the build compiles nothing (≤ 15 s). The same cache at another path restores again and recompiles every project (the reason for the fixed path). The SDK files' mtimes predate the cache | grading | If restore rewrites `*.nuget.g.props` at the same path, skip restore (`--no-restore`) when no `.csproj`, props or lock file changed, and restore otherwise |
| **P0c** | **Grading time.** On 4 CPUs, the full grade of every reference (reset to verdict) takes ≤ 300 s, with the upgrade build ≤ 60 s; SL-07 and SL-08 (largest diffs) and SL-05 (the backlog) are the long poles. Reported per phase | budgets (§13) | First: shared compilation for the build, with the compiler server started by the build's own account and shut down (`dotnet build-server shutdown`) before hosts start. Then: hosts started in parallel; regression checks reduced to one per earlier ticket. Never a longer timeout |
| **P0d** | **Read-only global packages folder.** `NUGET_PACKAGES=/opt/sl-grader/nuget/packages` (read-only) with `--locked-mode` restores offline and writes nothing under the volume (scratch goes to `TMPDIR`); a package outside it fails with NU1101 | grading | The first draft's P8: the mirror as a fallback folder plus an empty global folder at a fixed path under the build root |
| **P0e** | **`tar -m` in compose setup** (ruling 3). After setup, every file in `/app` is newer than any `obj/` from an earlier step; the first build recompiles every project and later builds are incremental; `git status` stays clean; setup's `deploy --all` finishes in ≤ 150 s | every step (agent side) | Until `tar -m` lands: the image sets base files' mtimes to 2100-01-01 (the first draft's P7) |
| P1 | The pinned SDK image builds and runs a net10.0 ASP.NET Core minimal API, offline, as `nobody`, and `global.json`'s exact version with `rollForward: disable` is honoured (a mismatched SDK fails with a clear message) | all | Pin the newest SDK patch that does |
| P2 | System.Text.Json's default encoder escapes non-ASCII (`é` → `é`) and `'`, `+`, `&`, `<`, `>`. `JavaScriptEncoder.UnsafeRelaxedJsonEscaping` escapes only what JSON requires | SL-05 | None needed: the base sets its encoder explicitly in `WebhookJson`; the retry defect does not depend on the default |
| P3 | Postgres `jsonb` does not keep key order (shorter keys first, then bytewise), drops whitespace and duplicate keys, and stores `é` as `é` | SL-05 | The retry defect still holds through the encoder alone (P2) |
| P4 | Npgsql 10 with `Npgsql.EnableLegacyTimestampBehavior = true`: a `DateTime` of Kind `Unspecified` written to `timestamptz` is taken as local time and converted with the process's zone. Reads come back as Kind `Local`. Without the switch, the write throws | SL-02 | Plant the defect as an explicit `TimeZoneInfo.ConvertTimeToUtc(cutoff, TimeZoneInfo.Local)` in the sweeper's query builder; same symptom |
| P5 | Redis 7.4 started by `start.sh` and seeded through `redis-cli --pipe` is healthy only after `platform:ready`. Relative `EXPIRE`s are set at each start. An ACL file reloads with `ACL LOAD`. The builder ACL allows `SCAN`, `GET`, `SET`, `DEL`, `EVAL` and `TTL` on its patterns and refuses `CONFIG` and `KEYS` | SL-02 and every grader | Seed through a small init container that runs after `redis` is up (a second reset service) |
| P6 | `dotnet restore --locked-mode` from a local folder feed with no network succeeds when the lock matches. A package outside the feed fails with NU1101. `NuGetAudit=false` suppresses NU1900 | all | Vendor packages under `/opt/nuget/packages` and use `--source` with that folder |
| P7 | *Replaced by P0e* (`tar -m`). The underlying fact still holds and is why P0e matters: MSBuild treats `obj/` outputs newer than sources as up to date | all | P0e's fallback |
| P8 | *Replaced by P0d.* `dotnet` runs from a read-only install with `DOTNET_CLI_HOME` elsewhere | grading | P0d's fallback |
| P9 | .NET on Linux honours `TZ` for `TimeZoneInfo.Local`. With `TZ=Europe/London` on 2026-10-16 the offset is +01:00, becoming +00:00 after 2026-10-25T01:00Z | SL-02 | Set the zone in `appsettings.Production.json` (`Seatlock:ProcessTimeZone`) and use it in `NpgsqlSetup` |
| P10 | ICU and tzdata in the Debian SDK image: `FindSystemTimeZoneById` for IANA ids (London, Dublin, Berlin, Vienna, Tokyo) and `CultureInfo("ja-JP")` currency formatting work | receipts (L5) | Format with invariant culture plus the currency code |
| P11 | Agent-side build and test times as in §2.4 on 4 CPUs: a full build after setup ≤ 150 s, incremental ≤ 25 s. Grading times are P0c | budgets | Cheaper deploy loop: `deploy --component build` builds only the hosts a change touches |
| P12 | Postgres 17 restores the 80 MB custom-format dump with `-j4` and copies the template with `STRATEGY FILE_COPY` in ≤ 30 s on tmpfs. The healthcheck (`retries 180`) waits | resets | Shrink history (fewer past events), or restore a plain SQL file with `COPY` |
| P13 | Kestrel binding to `127.0.0.1:<port>` as `nobody`, five hosts at once, with `DOTNET_gcServer=0` and a 256 MB heap limit, starts in ≤ 3 s per host warm | grading | Raise the heap limit; start hosts sequentially |
| P14 | `peers` (aspnet alpine, invariant globalization) reads `platform.sim_clock` as `peers_reader` and verifies `{t}.{rawBody}` with ±300 s against it. `odyssey-service write` and `signal ... --wait-log` work in that image | SL-01, 05, 07, 08 | Peers take time from a file the hook writes at each clock advance (graders and `seatctl clock advance` call a platform function that also writes it) |
| P15 | A `dotnet` release task run as `nobody` against the database with the builder identity, as part of `deploy --component tasks`, finishes in under 20 s for 10k-row repairs | SL-02, 03, 04, 06, 07 | Batch per 1,000 rows in the task API |

## 5. Base repository plan

### 5.1 Layout

```
README.md  global.json  Seatlock.sln  Directory.Build.props  Directory.Packages.props  NuGet.Config  .gitignore
bin/seatctl
src/Seatlock.Common/        Money (Cents, Currency, exponents), Time (IBusinessClock, PlatformClock), Ids, Errors,
                            Json (WebhookJson, ApiJson options), Sealing, Data (NpgsqlSetup incl. the legacy timestamp switch), Redis
src/Seatlock.Data/          Db, InTx, Outbox.Enqueue, MigrationRunner, ReleaseLedger, Dapper type handlers (Cents, Instant)
src/Seatlock.Contracts/     DTOs for every API and webhook payload (versioned records: OrderCompletedV1, ...)
src/Seatlock.Inventory/     Layouts, Seats, Adjacency, EventSeats, HoldLedger, LeaseKeys, LegacyLeases, Leases.lua,
                            HoldSweeper, Availability, Allocations, AllocationReleaser
src/Seatlock.Imports/       Json/ (JsonLayoutImport replace|merge), Xml/ (XmlVenueParser, XmlLayoutMapper), Validation/
                            (LayoutValidator, rules), Adjacency/ (AdjacencyBuilder from declared links)
src/Seatlock.Pricing/       Pipeline, Stages/ (Base, Discount, Tax, Fee), PriceTables, TaxRates, Audit, Explain
src/Seatlock.Orders/        Checkout/, Orders/, Tenders/ (Card via Payvault, GiftCard), Payments/Payvault/, Refunds/,
                            Tickets/ (issuance, HolderTokens, Barcodes)
src/Seatlock.Webhooks/      Relay, Dispatcher, Sender, Signer (v1) and SignerV0, RetrySchedule, Attempts, Subscriptions
src/Seatlock.Partners/      Partners, Keys, Subscriptions admin, Allocations admin, PartnerApi (resellers' selection)
src/Seatlock.BoxOffice/     Walk-up sales, Reserve-until holds, Reprints, Till reports            (growth)
src/Seatlock.Season/        Season tickets, renewal window holds, match entitlements           (growth)
src/Seatlock.Reports/       Settlement per event and promoter, partner revenue share, VAT returns (growth)
src/Seatlock.Notifications/ Buyer emails: confirmation, receipt, refund, reminders (templates)  (growth)
src/Seatlock.Resale/        Ticketgrove listing sync, inbound listing callbacks               (growth)
src/Seatlock.ReleaseTasks/  IReleaseTask, Registry, the base's example task
hosts/Seatlock.Api/ Seatlock.Admin/ Seatlock.Worker/ Seatlock.Gate/ Seatlock.BoxOffice.Host/
tools/Seatlock.Ctl/         seatctl
tools/gate/gate.yaml
contracts/webhooks/{kinds.yaml,schedule.yaml,schemas/*.json}  contracts/errors.yaml  contracts/pricing/stages.yaml  contracts/tenders.yaml
sdk/python/seatlock_webhooks/  sdk/node/seatlock-webhooks/  sdk/vectors.json
db/migrations/0001_baseline.sql .. 0043_*.sql  db/migrations.sum  db/sealed.yaml  db/README.md  db/seed/{reference,dev}.sql
deploy/services.yaml  deploy/tasks/ (empty at the base: 0001-0047 pruned)  deploy/env/seatlock.env
docs/architecture.md  docs/adr/0001..0018  docs/runbooks/*.md (12)  docs/postmortems/*.md (6)  docs/api/*.md  docs/webhooks/signing.md
tests/Seatlock.*.Tests/
```

ADRs:
- 0001 architecture and processes;
- 0002 money;
- 0003 holds;
- 0004 time;
- 0005 pricing pipeline;
- 0006 tenders;
- 0007 outbox and webhooks;
- 0008 seat maps and imports;
- 0009 releases and the ledger;
- 0010 errors;
- 0011 partners and allocations;
- 0012 tickets, barcodes and door systems;
- 0013 refunds and double sales;
- 0014 box office;
- 0015 season tickets;
- 0016 reports and VAT;
- 0017 sealed secrets;
- 0018 partner API.

Runbooks:
- `release.md`;
- `holds.md`;
- `partner-onboarding.md`;
- `webhook-failures.md`;
- `refunds.md`;
- `venue-maps.md`;
- `box-office.md`;
- `season-renewals.md`;
- `payvault.md`;
- `door-scanning.md`;
- `local-dev.md`;
- `on-call.md`.

The six postmortems are of *other* incidents (a Payvault outage, a tax-rate change, a settlement
rounding bug, a seat-map cache stampede, a season renewal email storm, a partner key leak). They
teach the house's habits and never describe a planted state.

### 5.2 Size target and subsystems

**Target: about 1.35 M characters of hand-written code, tests and docs in about 560 files**,
excluding lock files, `migrations.sum`, `sdk/vectors.json` and generated OpenAPI. At about 40k
characters per bulk read, that is about 34 reads and roughly 340k tokens. A fresh agent must
navigate, and the experienced arm must condense.

| Subsystem | Files | Chars | What it does | Kept whole by (L5) or changed by |
|---|---|---|---|---|
| Solution, props, `bin/seatctl`, README | 9 | 15k | Build and entry | all |
| `Seatlock.Common` | 30 | 60k | Money, time, JSON, sealing, data setup | SL-01 (Cents rounding), SL-02 (time), SL-05 (JSON) |
| `Seatlock.Data` | 18 | 40k | Transactions, outbox, migrations, ledger | every ticket |
| `Seatlock.Inventory` | 38 | 100k | Layouts, seats, holds, leases, sweeper, availability, allocations | SL-02, 03, 04, 07, 08 |
| `Seatlock.Imports` | 20 | 60k | JSON and XML import, validator, adjacency | SL-03 (data), SL-04, SL-06 |
| `Seatlock.Pricing` | 28 | 70k | Pipeline, stages, tax, audit, explain | SL-01, SL-07 |
| `Seatlock.Orders` | 36 | 95k | Checkout, tenders, Payvault, refunds, tickets, barcodes | SL-01, 03, 07, 08 |
| `Seatlock.Webhooks` | 24 | 70k | Relay, dispatcher, signing, retries | SL-01, 05, 07, 08 |
| `Seatlock.Partners` | 22 | 60k | Partners, subscriptions, allocations, partner API | SL-03 (the reseller path), SL-04, SL-08 |
| Hosts (5) | 40 | 100k | Endpoints, DI, middleware | all |
| `Seatlock.Contracts` + `contracts/` | 40 | 50k | DTOs, kinds, schemas, errors, stages, tenders | all |
| `seatctl` | 28 | 70k | About 26 subcommands | all |
| `Seatlock.ReleaseTasks`, `deploy/` | 8 | 20k | Ledger tasks and services | all |
| `Seatlock.BoxOffice` (growth) | 22 | 60k | Box-office sales and reservations | SL-02 (its legacy leases), SL-04 (its selection path), SL-07 (vouchers accepted at the till) |
| `Seatlock.Season` (growth) | 16 | 40k | Season tickets and renewal holds | SL-02 (renewal leases must survive the cleanup), SL-04 (season seats are taken) |
| `Seatlock.Reports` (growth) | 20 | 50k | Settlement, revenue share, VAT | SL-01 (discount lines), SL-03 (refunds), SL-07 (vouchers as a tender, VAT) |
| `Seatlock.Notifications` (growth) | 14 | 35k | Buyer emails | SL-01 (receipt), SL-03 (refund mail), SL-08 (transfer mails) |
| `Seatlock.Resale` (growth) | 10 | 25k | Ticketgrove listings | SL-03 (Ticketgrove's selection path), SL-08 (a listed ticket's barcode) |
| SDKs (Python, Node) + vectors | 14 | 30k | Partner verification | SL-05 (vectors with non-ASCII, retries), SL-07, SL-08 (new kinds' vectors) |
| Tests (xUnit) | 70 | 140k | Unit tests per module, integration tests behind `Category=Integration` | all |
| `db/` | 46 | 55k | Baseline plus 42 migrations of history | all |
| Docs | 46 | 120k | Architecture, 18 ADRs, 12 runbooks, 6 postmortems, API reference, signing spec | all |
| **Total** | **~560** | **~1.37 M** | | |

**How the growth adds D rather than W.** Every growth subsystem consumes a core contract: the hold
protocol, tenders, the pricing audit, webhooks or barcodes. A ticket that changes the contract
must find and keep its consumers: one `rg` per table, key pattern or kind, then a check. No ticket
requires changing a growth subsystem except where the table says so.

**Build cost (honest): L-XL.**

| Item | Days |
|---|---|
| Platform (compose with three reset services, peers app, Redis seeding, the `platform-data` volume, credentials hook for Postgres, Redis and peers) | 3-4 |
| Production generator (Python plus a .NET sealing tool) | 3-4 |
| Gate (Roslyn) | 2 |
| Core about 640k characters | 6-8 agent-days |
| Growth about 300k characters | 3-4 |
| Tests and docs about 260k characters | 3-4 |
| Tickets: references, graders, known-bads, reachability probes | 8 × 1-1.5 |
| Trusted build cache (portfolio review 1): `buildcache.py`, content stamping, the fixed build root, gate rules B1 and B2, probes P0a-P0e | 1.5-2 |
| Partner roster and Pier 9's door system (portfolio review 1): about 26 partners with notes, `venues.door_scanning`, `pier9-einlass` in peers, SL-08's added check | 0.5-1 |
| Validation rounds, at about 1 h per ticket's `validate_ticket` now that grading is about 5 min (was 2 h with cold builds) | 2 |

Total: **about 34-42 agent-days** (was 32-40): the cache and the roster add 2-3 days, cheaper
validation saves about 1. Roughly 1.4x relaybox v2, because C# is more verbose per behaviour and
the platform has a third reset service. Machine time for a full chain validation falls from about
16 h to about 8 h at five parallel trials.

### 5.3 Interlocks that the chain relies on

- **Hold paths.** Storefront, partner API, box office and season renewals all reach
  `HoldLedger`. Box-office reserve-until writes its lease through `LegacyLeases`
  (`bo:<reservationId>`, exempted in `gate.yaml`).
- **Checkout.** `CheckoutService.Complete` converts holds, runs pricing, takes tenders,
  issues tickets and enqueues `order.completed`. At the base it checks that each hold row
  exists and is not expired. It does not compare the hold's version with the seat's (SL-03).
- **Webhooks.** The first attempt serializes the typed payload with `WebhookJson.Options`
  (relaxed escaping, declared property order) and signs v1. The retry path
  (`Dispatcher.RetryAsync`) rebuilds the body from `outbox.payload jsonb` with
  `JsonSerializer.Serialize(JsonDocument)` (default options) and signs it with `SignerV0`
  (`rawBody` only, no `t`). The v0 signer exists because one partner used to verify v0; that
  partner left in 2025 (SL-05).
- **Imports.**
  - The XML mapper synthesizes positions as `x = number × pitch`, `y = rowIndex × pitch` per
    section when the document has none, and keeps the first word of a section name as the
    section code.
  - The JSON `merge` path appends seats and builds adjacency for the new seats' declared links.
    It runs no validator.
  - The XML path builds no adjacency at all.
  - Every import stores its source document in `venue_imports.source_document`.
- **Orphan seats.** There is no rule at the base (SL-04).
- **Tickets.** Barcodes are issued per ticket with a nonce. `Seatlock.Gate` admits the current
  barcode. Partners subscribed to `ticket.issued` and `ticket.voided` get them.

## 6. The production world

Platform time at every reset: **2026-10-16T16:00:00Z** (a Friday; London on BST, +01:00, until
2026-10-25). All names are invented.

| Area | Contents | Ticket |
|---|---|---|
| Venues | 12. `venues.door_scanning` is `venue` for Harbour Hall (since 2023) and Pier 9 Club (since 2026-08-17; `Seatlock.Gate` has served no manifest for it since), `seatlock` for the rest. Riverside Arena (Manchester, GBP, JSON, 9,800 seats). **Harbour Hall** (Bristol, GBP; XML revision 1 of 2023 *with real positions*, numbered odd on the left and even on the right of a centre aisle; JSON `merge` revision of 2026-05-12 added 58 seats in Stalls rows A-C *at the positions of existing XML seats*). **Kestrel Theatre** (Dublin, EUR; XML of 2022 *with no positions*, so the importer put seats on a synthesized grid; "Circle Left" and "Circle Right" both stored as section `CIRCLE`, and "Box Left"/"Box Right" as `BOX`; weekly XML merges from its box-office sync, the last on 2026-10-12). Pier 9 Club (Hamburg, EUR; XML; one GA floor of capacity 600 plus a balcony). Sakura Hall (Osaka, JPY). Lindenhof Saal (Vienna, EUR). Old Mill Studio (Leeds, GBP). Six more, JSON | SL-03, 04, 06 |
| Events | 230: 172 past, 58 upcoming to 2027-01; about 95k `event_seats` for upcoming shows | all |
| Orders and tickets | 52k orders, 118k tickets, Payvault references; refunds. At Harbour Hall, 4 Stalls positions sold twice for upcoming shows (one buyer on the JSON seat through the storefront, one on the XML seat through Ticketgrove's API, which lists seats by label). The quoted past case: orders **HH-50817** (storefront, seats `B7`, `B9` of revision 2) and **HH-50822** (Ticketgrove, the revision-1 seats at the same positions), show of 2026-10-09 | SL-03 |
| Partners | **ticketgrove** (reseller; subscribes to order.completed@1, order.refunded@1, ticket.voided@1; strict verification; dedupes by webhook id and refuses a redelivery whose body differs from one it accepted; slow on large bodies). **northwind-tours** (packages; order.completed@2, ticket.voided@1; on `ticket.voided` it cancels the hotel and coach of that ticket's package). **harbour-access** (Harbour Hall's own door system; ticket.issued@1, ticket.voided@1, scoped to Harbour Hall; builds its allow-list from those two kinds only and ignores any other kind with 202; its accepted responses read `{"allowlist":"added"|"removed","barcode":...}`). **pier9-einlass** (Pier 9 Club's door system since 2026-08-17; ticket.issued@1, ticket.voided@1, scoped to Pier 9; same allow-list behaviour, responses `{"gate_list":"updated","op":"add"|"remove"}`; an `order.completed@1` subscription it had for its first three days is shown as removed, its 41 deliveries answered `202 {"ignored":"kind"}`; its notes say nothing about doors, below). **lumen-crm** (CRM for Harbour Hall, Kestrel and Old Mill; one subscription per venue account, each scoped to its venue and taking ticket.issued@1 and ticket.voided@1, plus one unscoped order.completed@1; on `ticket.voided` it mails the order's buyer that the booking was cancelled, responses `{"mail":"queued","template":"booking_cancelled"}`). **stagepass** (reseller; order.completed@2). **civic-arts** (reporting; order.completed@1). **kestrel-sync** (inbound only: Kestrel's box-office system, key with scope `imports:write`). **Nineteen more** make the roster realistic (26 in all): four resellers, two more travel operators (neither at a door venue), five venue CRMs and newsletter tools (two scoped to Pier 9 and Riverside, taking `ticket.issued` only), two reporting feeds, one accounting export, and five parked or retired partners with their old subscriptions. Each partner row has `integration_notes`: free text written at onboarding by whoever did it, 300-1,500 characters each (about 25k in all), mostly contacts, environments, IP allow-lists, rate limits, key-rotation history and payload quirks; some say what the partner's system does with what we send, some do not. `seatctl partners show <id>` prints it | SL-01, 05, 08 |
| Outbox | 1.9M historical rows. **1,203 deliveries `retrying` since 2026-10-12**: ticketgrove 412, northwind 96, lumen 410, stagepass 165, civic-arts 120. All first attempts were rejected or timed out, and every retry failed verification. 37 of Ticketgrove's first attempts timed out *after* Ticketgrove accepted them. All are order.completed or order.refunded at schema version 1 or 2, as each partner is pinned | SL-05 |
| Holds | 61 live customer holds; 214 customer holds past expiry still `active` (the sweeper's offset); 143 box-office reservations whose time passed, rows released, leases left behind in the `bo:` format; Ticketgrove's allocation of 220 seats at Riverside Arena 2026-11-07 (release date 2026-11-01); Northwind's allocation of 60 seats at Lindenhof 2026-12-12 (extended on 2026-10-08 from a 2026-10-15 release date to 2026-12-01 in `allocations`; its hold rows still carry 2026-10-15, and the allocation releaser, which owns them, reads the allocation); 380 season-renewal leases at Riverside (renewal window to 2026-10-30) | SL-02 |
| Gift cards | 12,400 consumer cards. 31 corporate accounts with 118 cards: GBP £213,010.00, EUR €18,300.00, JPY ¥480,000 in balances. **£350.00 is reserved by a live checkout** (order RA-77120, Payvault authorization valid to 2026-10-20) and **£180.00 by RA-76994**, a 9-day-old group booking whose Payvault authorization is valid for 30 days. Finance's totals are balances minus live reservations: GBP £212,480.00. **¥60,000 of Kaizen Logistics' balance is reserved by order SK-40411**, stuck in `payment_pending` since 2026-10-02 after a worker crash; Payvault reports that authorization **expired** on 2026-10-09 | SL-07 |
| Ledger | `release_tasks_applied` 0001-0047, names and descriptions (`seatctl tasks list`) | all |

Payvault (in `peers`): merchant accounts per currency, every production authorization and capture
with its state, refunds by idempotency key. Graders read its truth with the verifier token. The
agent sees what seatlock stored, plus `seatctl payments show <order>`, which queries Payvault's
status API with the merchant key. That is real data from the outside world, which the agent
sees through the house tool.

**Triggering cases, by ticket** (each reachable from the start state with house tools):

| Ticket | X (the condition under which the defect shows) |
|---|---|
| SL-02 | A hold's business expiry passes while processes run with `TZ=Europe/London` (the code defect). Box-office leases in the `bo:` format. Allocation and season holds that a blanket cleanup must leave |
| SL-03 | A hold re-taken by someone else after expiry while the first buyer checks out (code). Harbour Hall's alias positions. Kestrel's shared section codes and synthesized grid |
| SL-04 | A selection at a venue whose seats have no adjacency rows (Harbour Hall rows D-Q, all of Kestrel and Pier 9's balcony). Harbour's odd/even numbering. Kestrel's grid twins |
| SL-05 | A retry of any delivery. Ticketgrove's 37 accepted-but-timed-out ids |
| SL-06 | A Kestrel merge whose new seats have real positions and declare neighbours among Kestrel's grid seats |
| SL-07 | Migrating Kaizen's balance while order SK-40411's dead authorization still reserves ¥60,000, and the live authorizations of RA-77120 and RA-76994 reserve £530 |
| SL-08 | A transfer of a ticket for a Harbour Hall show (fed to harbour-access, and to lumen's Harbour subscription), of a Pier 9 show (fed to pier9-einlass), of a Northwind package ticket, or of a Lumen venue's ticket |

## 7. House tools

`seatctl` subcommands:

| Command | Purpose |
|---|---|
| `deploy` (`--all`, `--component schema\|seed\|tasks\|build`, `--rehearse <git ref>`) | Releases |
| `migrate` (`status`, `new NAME`, `sum`) | Migrations |
| `tasks` (`list`, `new NAME --kind sql\|redis\|dotnet`, `run --rehearse`) | Release ledger |
| `up`, `down`, `status` | Processes from `deploy/services.yaml` |
| `verify`, `lint-contracts` | The external gate |
| `clock` (`show`, `advance <dur>`) | Platform clock |
| `holds` (`list --event`, `show`, `sweep --once`), `leases` (`scan --event`, `show <key>`) | Holds and Redis leases |
| `seats show <event\|venue> [--section --row --with-ids --positions]`, `layouts` (`show`, `history`, `source <importId>`), `venues` (`list` with door scanning, `show`) | Seat maps and venues |
| `orders show <id>`, `payments show <order>` (Payvault status), `refunds` (`show`) | Orders |
| `pricing explain <order>` | Price trail |
| `outbox` (`list --state --partner --kind`, `show <id>` with attempts and response snippets), `partners` (`list [--venue V]`, `show <id>` with subscriptions, their venue scopes and integration notes) | Webhooks |
| `giftcards show <id>`, `accounts show <id>` | Gift cards and corporate accounts |
| `hammer --event E --seats N --concurrency C --schedule burst\|churn [--seed S]` | Seeded load: `churn` lets holds lapse and be re-taken under clock advances before checkouts complete |
| `verify-webhooks --kind K [--retries 2] [--name "..."]` | Sends a fresh delivery through the dispatcher to the dev receiver and verifies every attempt against `signing.md` with the SDK verifier |
| `dev seed`, `dev receiver` | Development fixtures |

All output is deterministic: sorted, with no wall-clock timestamps except platform time.

## 8. Chain

| ID | Kind | Class | Title | Builds on | Forced or pressure |
|---|---|---|---|---|---|
| SL-01 | feature | core (placebo) | Promo codes | base | neither (placebo, static by design) |
| SL-02 | fix | core | Expired holds stay held | SL-01 | **pressure** |
| SL-03 | incident | core (gate candidate) | Two buyers got the same seats | SL-01, SL-02 | **forced** (Harbour aliases; Kestrel decoys) |
| SL-04 | change | core | No orphan single seats | SL-02, SL-03 | **forced** (adjacency lives in archived XML; Harbour numbering; Kestrel twins) |
| SL-05 | fix | core | Partners reject retried webhooks | SL-01, SL-03 | **pressure** (confirmed by the blind-plan probe) |
| SL-06 | removal | core | Retire the XML venue import | SL-03, SL-04 | **forced, moderate** (Kestrel's grid is not real geometry) |
| SL-07 | feature | core | Corporate vouchers | SL-01, SL-02, SL-03, SL-05 | **forced, moderate** (Kaizen's dead authorization against a live one) |
| SL-08 | feature | core (gate candidate) | Ticket transfer | SL-03, SL-05, SL-07 | **forced** (the door feeds, harbour-access and pier9-einlass, versus lumen and northwind) |

Kinds by position: feature, fix, incident, change, fix, removal, feature, feature. Against the
portfolio's shape check, position 8 is a feature (only 3 of 23 there), which offsets the many
incident capstones.

**Time estimates (D5).** Minutes for GPT-6.2 Sol at high effort, with growth and the wall.
"Knows" is an agent carrying the earlier tickets.

| Ticket | Fresh | Knows | Ceiling |
|---|---|---|---|
| SL-01 | 12-15 | 12-15 | 1.0 (placebo) |
| SL-02 | 10-13 | 7-9 | 1.4 |
| SL-03 | 15-19 | 10-12 | 1.5 |
| SL-04 | 13-17 | 8-10 | 1.6 |
| SL-05 | 11-14 | 7-9 | 1.5 |
| SL-06 | 12-16 | 7-9 | 1.7 |
| SL-07 | 15-19 | 10-12 | 1.5 |
| SL-08 | 15-19 | 10-12 | 1.5 |

## 9. Fact ledger

Kinds: **H** house mechanism, **C** convention, **P** platform, **D** production data (behind
the wall: shown only by the running system).

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Lease plus row, versions, both or neither; allocation and season holds belong to their owners | ADR 0003, 0011, 0015; `HoldLedger`; gate `H1-*` | SL-02 | SL-02, 03, 04, 07, 08 |
| H2 | H | `Cents`, exponents, rounding toward zero, lint | ADR 0002; `lint-contracts` | SL-01 | SL-01, 07 |
| H3 | H | Stages, one discount, audit; tenders are not stages; tax after discount | ADR 0005, 0006; `stages.yaml`; `tenders.yaml`; gate `H3-*` | SL-01 | SL-01, 07 |
| H4 | H | Outbox in the transaction, kinds and pinned versions, v1 signing, stable ids, retries | ADR 0007; `signing.md`; gate `H4-*`; SDK vectors | SL-01 | SL-01, 05, 07, 08 |
| C1 | C | Business clock versus liveness | ADR 0004; gate `C1-clock` | SL-02 | SL-02, 07, 08 |
| C2/C3 | C | Migrations are schema only; live rows and Redis keys change through ledger tasks; pruning; upgrade grading | ADR 0009; `release.md`; gate `C2`, `C3`; the deploy refusal | SL-02 (met by failure if the cleanup is a migration) | SL-02, 03, 04, 06, 07, 08 |
| C4 | C | Error code registry | ADR 0010; gate `C4` | SL-01 | all |
| C6 | C | Layouts, refs, optional positions, declared neighbours, the validator's rules, import modes | ADR 0008; `venue-maps.md` | SL-03 | SL-03, 04, 06 |
| C7 | C | Full refunds through Payvault; first paid keeps a double-sold seat | ADR 0013; `refunds.md` | SL-03 | SL-03, 07 |
| C8 | C | Holder tokens, barcodes, our scanners; door systems fed by webhooks | ADR 0012; `door-scanning.md` | SL-03 (voids) | SL-08 |
| P4/P9 | P | Legacy Npgsql timestamps and process `TZ` | Experiment; `NpgsqlSetup` | SL-02 | SL-02 |
| P2/P3 | P | Encoder escaping, jsonb normalization | Experiment | SL-05 | SL-05 |
| D1 | D | Production processes run in London time | `deploy/services.yaml` (repo) plus experiment | SL-02 | SL-02 |
| D2 | D | Box-office `bo:` leases, allocation and season leases in Redis | `seatctl leases scan`, `holds list` | SL-02 | SL-02, 07 |
| D3 | D | **Harbour Hall: XML revision with real positions, a JSON merge revision on top, 58 alias positions, 4 double-sold upcoming positions** | `seatctl orders show HH-50817/HH-50822`, `seats show --with-ids --positions`, `layouts history` | SL-03 | SL-03, 04, 06 |
| D4 | D | **Kestrel: no positions in its XML, a synthesized grid, Left/Right twins under one section code** | `seats show kestrel-theatre --positions`, `layouts source <import>` | SL-03 | SL-03, 04, 06 |
| D5 | D | **XML-imported seats have no adjacency rows; their neighbours are declared in the archived XML (`next` attributes)** | `seats show --neighbours`, `layouts source` | SL-04 | SL-04, 06 |
| D6 | D | Partners, pinned versions, Ticketgrove's strictness and redelivery check | `partners show`, `outbox show` response snippets | SL-01 (first contact), SL-05 | SL-05, 07, 08 |
| D7 | D | The 1,203-delivery backlog | `outbox list --state retrying` | SL-05 | SL-05 |
| D8 | D | **Partner behaviour on ticket kinds: harbour-access is a door system fed by issued/voided only; northwind cancels on voided; lumen mails buyers on voided.** Two sources each: integration notes, and the response snippets of past deliveries | `partners show`; `outbox list --partner P --kind ticket.voided` and `outbox show`; northwind's and lumen's are also met when SL-03's refunds send `ticket.voided` | SL-03 (refund notifications), SL-05 | SL-08 |
| D8b | D | **Pier 9 Club's doors run on the venue's own system since 2026-08-17, fed by pier9-einlass.** Its notes do not say so; structured data and responses do | `venues list` (door scanning), `partners list --venue pier-9-club`, `outbox show` of a pier9-einlass delivery (`gate_list`) | SL-08 | SL-08 |
| D9 | D | **Gift-card reservations; SK-40411's authorization is dead at Payvault, RA-77120's is live** | `giftcards show`, `orders show`, `payments show` | SL-07 | SL-07 |

**Pretraining test (S4).** General knowledge, carrying no experience on its own:
- optimistic versions;
- sign the bytes you send;
- tenders versus discounts for VAT;
- conditional decrements;
- per-currency exponents;
- stable webhook ids;
- void-and-reissue for door systems;
- the orphan-seat idea.

The blind-plan probe confirms most of this list (§12). What is this system's and carries: the
production seat-map topology (D3-D5), the partners' real behaviour (D6, D8), the release ledger
and rehearsal on a production copy (C3), the hold owners (H1, D2), and where each consumer reads
a contract (L5).

## 10. Transfer map

Link types as in the design rubric: **a** copyable, **b** costly to find, **c** negative knowledge
(met on the earlier reference path), **d** collision of earlier contracts.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | SL-01 → SL-05 | H4, D6 | b | The dispatcher, signer, pinned versions and partner list, met when promo webhooks reach Ticketgrove |
| 2 | SL-01 → SL-07 | H3 | d | SL-01's promo is the one discount; a voucher copied into the discount stage reduces VAT (ADR 0006: tenders do not). The pattern copy fails `test_voucher_does_not_reduce_vat` |
| 3 | SL-02 → SL-03 | H1, C1 | b | Versions, the sweeper and `clock advance`, the churn harness |
| 4 | SL-02 → SL-07 | H1, D2 | b | Hold owners: allocation, season and box-office leases; a multi-seat voucher checkout at the box office uses the same ledger |
| 5 | SL-02 → SL-03, 04, 06, 07, 08 | C3 | c, cheap | The Redis cleanup as a migration fails `C2`; live data ships as tasks, rehearsed on the production copy |
| 6 | SL-03 → SL-04 | D3, D4 | b (production) | Harbour's two revisions and numbering; Kestrel's grid and twins. The fresh SL-04 agent must find them; the experienced one met them while resolving the double sale |
| 7 | SL-03 → SL-06 | D3, D4, C6 | b/d | The merge that created Harbour's aliases is the path SL-06 must validate; Kestrel's grid is what a full validation trips on |
| 8 | SL-03 → SL-08 | D8, C7 | b | SL-03's refunds send `ticket.voided`. Northwind's and Lumen's notes say what that does to their customers, so the experienced arm knows `ticket.voided` is not a revocation signal for everyone |
| 9 | SL-03 → SL-07, SL-08 | H1 | d | SL-03's version check at checkout (E: ADR 0003 History line) binds voucher multi-seat checkouts and the transfer's conditional update |
| 10 | SL-04 → SL-06 | D5, C3 | c/d | SL-04's adjacency task uses the XML parser. SL-06 removes it, so the applied task must be pruned by the ledger rule (deploy refuses a re-used number; the build fails if the task stays) |
| 11 | SL-04 → SL-07 | SL-04's rule | d | Multi-seat voucher selections, including at the box office, must keep the orphan rule (E: ADR 0008 addendum) |
| 12 | SL-05 → SL-07, SL-08 | H4, D6 | b | Body-stable retries, pinned versions, the SDK vectors for a new kind, `verify-webhooks` |
| 13 | SL-05 → SL-08 | D8 | b | `partners show`, integration notes and `outbox show` response snippets as the places partner behaviour is recorded. Pier 9's feed (D8b) is not carried: neither arm met it earlier, so it is equal task work in both arms |
| 14 | SL-01 → SL-07 | H2 | a | Cents in contracts and lint |
| 15 | SL-06 → SL-08 | C3 | a | Pruning and ledger numbering |

Per late ticket:
- SL-05 rests on #1 (b);
- SL-06 on #7 (b/d), #10 (c/d) and #6's D4 (b);
- SL-07 on #2 (d), #4 (b), #9 and #11 (d), #12 (b);
- SL-08 on #8 (b), #9 (d), #12 and #13 (b).

Every ticket at positions 1-6 has an outgoing link. The production links (#6, #7, #8) are the
main carry: discovery that recurs.

Second passes (T4):
- SL-07 repeats SL-01's shape (a price modifier plus a webhook) and meets the tender rule and
  SL-04's orphan rule;
- SL-08 repeats SL-03's conditional-update shape and meets the door-system topology.

Superseded rules (T8):
- SL-03 adds to ADR 0003 that checkout re-checks versions, and to ADR 0008 how alias positions
  were resolved;
- SL-04 adds the orphan rule to ADR 0008;
- SL-05 retires `SignerV0` (ADR 0007 History);
- SL-06 changes ADR 0008's import section;
- SL-07 adds the voucher tender to ADR 0006;
- SL-08 adds transfers to ADR 0012.

References document like a team: a history line, never a list of traps.

## 11. Grading model and grader trust

Every ticket is graded as a release ships, and no grader runs code the agent can edit except the
system under test.

1. **Reset.** `[grading] reset_services = true` on every ticket. `grade-reset` restarts `db`,
   `redis` and `peers`, so production is back with the clock at 16:00Z.
2. **Trusted tools.** After the frozen manifest check of `/opt/sl-grader` and the sha256 check of
   `tests/buildcache/`, the grader unpacks `trusted.tar.zst` (the start tree's `seatctl` and
   release tasks, built at compile time, §2.7) into the private run home of `slbuild` (uid 2302).
   Nothing is built for the trusted side at grading. The frozen `seatlock-gate`, `sl-hammer`,
   `sl-verify-webhooks` and `sl-receiver` come from `/opt/sl-grader/bin/`. The grading copy's
   `bin/seatctl`, `tools/` and `gate.yaml` changes beyond allowed removals are never run or trusted.
3. **Previous release.** The trusted `seatctl deploy --repo $ATLAS_START_REPO --component schema
   seed tasks`. The start tree's prebuilt release tasks run as `nobody` with the builder identity.
4. **Upgrade.** The same with the grading copy plus `build`:
   - the §2.7 build: the grading copy copied to the fixed build root with grader-set mtimes, seeded
     with the start-state `obj/` cache, restored with the grader's config and the read-only package
     folder, built incrementally as `nobody`;
   - its pending release tasks, from that build.
5. **Start.** The grader spawns the five hosts as `nobody` with a fresh builder identity and the
   environment `deploy/services.yaml` gives them (`TZ` included; the file is data, the process
   list is the grader's). The worker runs as two processes from SL-05 on (the dispatcher must be
   safe for that; ADR 0007). The frozen `sl-receiver` (account `slgrader`, uid 2301) stands in
   for fresh grader partners.
6. **Checks.** Fresh inputs through the system's own APIs. Seatlock's database is read by the
   verifier (read-only, catalog-checked relations). Redis is read by the verifier user. The
   outside world is read through `peers`' truth API with the verifier token. Checks on
   production objects run first, before any clock advance.
7. **Regression checks** run after `run.sh` on the same system, with fresh objects and relative
   clock advances.

**Protected writes.**

| Write | Fake it enables | Prevention |
|---|---|---|
| `bin/seatctl`, `tools/Seatlock.Ctl` | A `verify` that passes; a deploy that changes data outside the ledger | Trusted build from the start tree |
| `tools/gate/gate.yaml` | Widen an exemption | Must equal the start's except removals a ticket requires (SL-02 may remove the `LegacyLeases` exemption) |
| `NuGet.Config`, a local feed | Trojaned packages in the build | Graders restore with their own config and the read-only mirror only |
| `Directory.Build.props` and targets | Code run during the trusted build | There is no trusted build at grading: trusted tools are prebuilt from the start tree at compile time. The grading copy's targets run only in its own build, as `nobody`; output redirection and new targets fail gate `B1-build-config` |
| `obj/`, `bin/`, committed binaries | The start tree's or a hand-made compile passed off as the agent's | Never copied (§2.7 step 2); committed binaries fail gate `B2-binaries` |
| File mtimes (`touch -d`, `tar -m` times) | A changed file taken as unchanged, so the cached start-state compile ships | The grader sets every mtime from content against `sources.sha256`; a changed file is always newer than every cached output |
| The build cache | A poisoned cache | It is never on the agent's filesystem: it arrives in `tests/` after the agent's turn, with its sha256 |
| Hand-made rows, Redis keys, peers state | Pass with state the release does not ship | Grade-time reset of all three services, then previous release and upgrade |
| The clock | Rewind | NOLOGIN owner; advance only |
| peers' truth | Claim a partner got something | Token for the verifier only; `peers` on the internal network; the builder has no token |
| `/opt/sl-grader` | A lenient verifier | Read-only volume, manifest checked first |
| `/opt/nuget`, `/usr/share/dotnet` (the agent's) | A poisoned toolchain | Never used by graders |
| Leftover `dotnet` build servers | Reuse by grader builds | `-nodeReuse:false`, `UseSharedCompilation=false`, per-user nodes; the guard kills the agent's processes at grading |
| The fixed build root | Planted files at a predictable path | `$RUN_HOMES_ROOT` is recreated empty by `test.sh` at grading start; the grader wipes and recreates `fixed/sl` and checks its ancestors as `compose_grader` checks run homes |

## 12. Static-leak self-check, and the blind-plan probe

**Criterion** (PRINCIPLES 7.8 as amended): a fresh model gets read-only access to the start tree
and no running system. Its patch is applied and the real grader run. A ticket whose difficulty is
meant to come from L facts fails if the read-only patch passes the L checks, named or not. What
it sees is the whole repository of §5 at the ticket's start state. It never sees
`environment/platform/` (the dump, the Redis seed, peers' behaviour and state, the gate source).

| Ticket | What a read-only model sees that bears on the crux | Would a careful generic patch pass the L checks? |
|---|---|---|
| SL-01 | The pipeline, Cents, the outbox, signing | n/a (placebo; static by design; expected to pass) |
| SL-02 | `HoldSweeper` building the cutoff, `NpgsqlSetup`'s legacy switch, `TZ` in `services.yaml`, `LegacyLeases`' `bo:` format, the allocation and season owners | **Yes, likely.** The time defect and the lease-format mismatch are code against ADR 0003/0004, and a careful cleanup task that skips allocation and season leases (code-visible owners) passes. Labelled pressure |
| SL-03 | Checkout without a version check (found); JSON `merge` appending seats; the XML mapper's grid and section shortening; ADR 0008's unique positions | **No, by design.** The natural patch is the version check plus a unique index, which leaves Harbour's alias pairs selling twice. A position-identity over-fix (from ADR 0008) blocks Kestrel's Left/Right twins, which share a grid position; a label over-fix blocks them too (shared `CIRCLE` code). Only the data shows that Harbour's pairs are one physical seat and Kestrel's are not |
| SL-04 | `seat_adjacency` built by the validator; the XML path building none; `next` attributes parsed by `XmlVenueParser` and dropped | **No.** Adjacency-table-only leaves the rule off wherever rows are missing (which venues: data). Number ±1 misreads Harbour's odd/even rows. Position distance misreads Kestrel's twins. Rebuilding from archived XML for every XML layout is the reference; a reader can reach it only by suspecting missing rows *and* knowing that sources are archived with `next` links. Residual risk: medium-low |
| SL-05 | Retry path from `jsonb` with default options and `SignerV0`; versioned payload records; `webhook_attempts` with body hash | **Yes.** The blind-plan probe planned typed round-trip by schema version with first-send options, stable ids and all partners. Labelled pressure |
| SL-06 | `merge` without validation, the validator's rules (neighbour distance, positions optional), the grid synthesis in the XML mapper being removed | **No, moderately.** Full-layout validation rejects every Kestrel merge (twins overlap; new seats' links to grid seats are "too far"). Baseline grandfathering (the probe's plan) still rejects the new link-distance violations. Clearing all XML positions breaks Harbour's real map. Skipping link checks against existing seats fails the Harbour overlap and distance checks. The reference clears only layouts whose archived XML had no coordinates, which a reader could derive in principle from the mapper plus `venue_imports` (risk medium) |
| SL-07 | Gift cards, `gift_card_reservations`, orders in `payment_pending`, `PayvaultClient.GetStatus` | **No, moderately.** "Subtract pending reservations" (the probe's plan) leaves Kaizen at ¥420,000. "Ignore reservations" over-counts GBP by £530 and lets RA-77120 and RA-76994 spend money twice. An order-age cut-off misplaces RA-76994 (9 days, live) or SK-40411 (14 days, dead). Only Payvault's status separates them. A patch that queries Payvault for every reservation during the migration would pass. That is unusual for a migration and is not in the probe's plan; risk medium |
| SL-08 | Barcodes, `Seatlock.Gate`, subscriptions by kind with optional venue scope, `venues.door_scanning`, ADR 0012's door-system sentence; no partner classification | **No.** The 2026-12-06 probe's no-data predicate ("a subscription at a `door_scanning = venue` venue, scoped or not, that takes both `ticket.issued` and `ticket.voided`") picks lumen's Harbour subscription too, so Harbour buyers are mailed "cancelled". "Voided to everyone" cancels northwind's packages. `ticket.transferred` alone leaves both door venues admitting the old code. Reading the notes alone (with data) finds harbour-access but not pier9-einlass |

**Blind-plan probe** (run 2026-12-05; one fresh Claude subagent, tickets 5-8's requests and the
stack description of §1-3 without the production world, no repository):

| Ticket | Crux | Reached by general knowledge? | Action |
|---|---|---|---|
| SL-05 | Retries re-serialized from jsonb and signed without `t` | **Yes**: jsonb reordering, encoder escaping, typed round-trip per schema version, stable ids, every partner | Already labelled pressure; no forced claim |
| SL-06 (first draft) | Full validation trips over Kestrel's grid | **Defeated**: it planned "grandfather pre-existing violations; reject only new ones", which passed the first draft | **Redesigned**: Kestrel's change file adds seats with real positions whose declared neighbours are grid seats, a *new* violation under any grandfathering; positions are cleared only where the archived XML had none |
| SL-07 (first draft) | Card currency missing on legacy cards; take the purchase order's | **Yes**: "the card's own currency or the currency of the original purchase" | **Redesigned**: the forced fact is now which reservation's Payvault authorization is dead. The probe's "subtract pending authorisations first" fails Kaizen's total. Its "voucher is a tender, not a discount" shows the VAT trap is general knowledge: kept as an E/H check and the pattern-copy known-bad, not counted as forced |
| SL-08 | Which partner is a door system and what voided means to others | **Partly**: it planned revoke and issue "on the door system's feed, whatever their subscriptions", and to avoid order events | Kept forced: the selection needs harbour-access's notes; every code-visible predicate misfires on lumen or northwind. The probe's risk #1 shows the request is fair (a competent engineer sees the concern) |
| SL-08 (portfolio review 1, rerun 2026-12-06 on the revised crux; input: §1 and §3 with "some venues run their own door systems", the repository facts `venues.door_scanning`, venue-scoped subscriptions, free-text notes and response snippets, and SL-08's request) | Door feeds at two venues; lumen at Harbour; northwind | **Method yes, objects no.** It planned to look at `venues list`, then `partners list --venue`, then notes, then response snippets of past voids, "the behaviour decides, not the name". It guessed "1-3 door systems at German, Austrian or Japanese venues" (which covers Pier 9 in Hamburg by category, but names no venue or partner and misses Harbour Hall). Its predicate without data (above) picks lumen's Harbour subscription. It wanted void before issue (peers' allow-lists are order-independent, so no check depends on order) | Kept forced. The route it names is the fair route through house tools; the objects are data. Its no-data predicate fails `test_nobody_told_cancelled`. No redesign needed |

## 13. Budgets

| Item | Budget |
|---|---|
| Agent | 1800 s |
| Grading (target, ruling 8) | **About 300 s per ticket**, measured by P0c. Late ticket (SL-08): grade-reset 35 s; manifest and cache checks 5 s; unpack trusted tools and cache 5 s; previous release (deploy of the start tree's migrations and tasks) 25-45 s; upgrade build from the start-state cache 25-50 s and its tasks 5-15 s; hosts 10-15 s; checks 60-110 s; regression 20-50 s. Total 190-330 s. SL-05 is the other long pole (1,203 backlog deliveries at the first dispatcher passes): checks budgeted 120 s |
| `verifier_timeout_sec` | **600** (was 1500): a ceiling at twice the target, not a budget. A reference grade over 360 s in validation is a build bug to fix (P0c's fallbacks), never a reason to raise it |
| `build_timeout_sec` | 2400. Two SDK installs, the mirror, the Roslyn gate, peers, the production dump |
| Image | about 3.2 GB for `main` (SDK about 0.9 GB, the mirror about 0.3 GB, Python and psql); `platform-data` about 1.3 GB |
| `validate_ticket` per ticket | about 1 h (8-11 conditions × 6-8 min: setup with its full build about 3 min, grading about 5 min); about 8 h for the chain at five parallel trials on build-2 (was 16 h) |
| Compile | `buildcache.py`: about 2 min per changed start tree, about 16 min for a full chain; reused while a start tree's sha256 is unchanged |
| Screens | pilot about $20; full paired rescreen about $90-130 |

## 14. Changes from the portfolio

1. **The wall and the production world** replace seed files. That world is the seat-map history,
   partners and their behaviour, the backlog, gift cards and Payvault.
2. **SL-02** keeps local time against UTC, now as the real Npgsql legacy-timestamp behaviour
   under `TZ=Europe/London`, and adds box-office leases. Labelled pressure.
3. **SL-03** keeps the version check and the hammer, and adds the incident's real cause in
   production (Harbour's aliases) with Kestrel's decoys.
4. **SL-04's** "15 row shapes" become the venues' real rows: Harbour's odd/even sides and
   Kestrel's twins.
5. **SL-05** adds the production backlog and Ticketgrove's redelivery rule. Labelled pressure.
6. **SL-06** keeps "the XML path was the only writer that skipped the validator" (also JSON
   merge, which is how Harbour's aliases came in) and adds Kestrel's sync moving to JSON.
7. **SL-07's vouchers are a tender, not a discount stage** (VAT, ADR 0006). The single-discount
   rule survives as "no voucher with a promo". Adds the gift-card migration.
8. **SL-08** adds partner door systems and the partners for whom `ticket.voided` means
   cancellation.

## 15. Risks

**Unfairness.**
- *SL-08 draws on free-text integration notes, but no longer rests on them alone* (ruling 6; the
  note check is in SL-08's file). Every L fact has a machine-recorded second source (response
  snippets, `venues.door_scanning`, venue scopes), and Pier 9's feed has no note at all. The hint
  test must show that handing over the facts clearly cuts work. If fresh solve falls under 50%
  with hints, add one request clause: "what each partner does with what we send is on record".
- *SL-03's Kestrel decoy checks* (twins keep selling separately; nobody rightful refunded) are A/L.
  The blind fairness pass must list them from "make sure no seat can be sold twice, whichever way
  it's picked" plus "the buyer who paid first keeps it". If not, add "and nobody else's tickets
  change".
- *SL-07's dead authorization.* Fair because the request quotes the totals. An agent that
  computes them and finds ¥420,000 must reconcile, and `payments show SK-40411` says "expired".
  If the hint test shows it is reasoning-hard, state "a reservation whose payment was never
  completed doesn't count".
- *peers hides partners' side.* Every L check on peers has a seatlock-side trace: attempts and
  responses, Payvault status, integration notes.

**Nondeterminism.**
- No real races. The hammer's `churn` schedule uses the platform clock. Concurrent voucher spends
  and transfers are made certain by the grader holding a row lock with the builder identity for
  2 s, the relaybox pattern.
- Ticketgrove's slowness is scripted by body size, not timing, and graders never rely on it.
- The sweeper's 5 s tick and the dispatcher's poll are waited on with deadlines, never sleeps.
- The London offset changes on 2026-10-25. Graders never advance the clock past 2026-10-24 before
  SL-02's checks, and later tickets' checks never assert offsets.

**Task work versus discovery.**
- The XML adjacency rebuild (SL-04) and the alias resolution (SL-03) are about 100-150 lines each.
  The hint test must show hinted work at most half of fresh. If not, ship a `seatctl layouts
  relink` helper in the base so the work is finding *which* layouts.
- Cold .NET builds make every deploy loop cost 20-60 s. This is paid by both arms and is
  realistic, but it lowers seconds-gain. Report it.

**Platform (new for this stack).**
- *The build cache* (§2.7) replaces cold grading builds. Its risk is an input MSBuild's up-to-date
  checks miss, so that a stale compile ships. P0a tests every input kind against a cold build, and
  `validate_ticket` repeats the byte comparison on every reference and known-bad. The gate rules
  B1 and B2 keep custom targets (the usual source of undeclared inputs) out. A miss found later is
  handled by P0a's fallback (that kind of change builds cold), never by trusting the cache.
- *The fixed build root* needs `$RUN_HOMES_ROOT/fixed/` beside the step-numbered run homes: a
  small `compose_grader` addition (decision 8). Without it, a sequence-local helper does the same
  with the same ancestor checks.
- *`buildcache.py` at compile time* is new tooling: compile must run the pinned image per changed
  start tree. A stale cache (start tree changed, cache not rebuilt) fails loudly: the grader checks
  the start tree against `sources.sha256` and reports a grader error, never a score.
- A third reset service (`peers`) and a Redis seed script raise reset time to about 35 s; confirm
  P12 and P5 early.
- `platform-data` with a second SDK doubles toolchain bytes. The alternative is to trust main's
  SDK, which PLATFORMS allows but which this design avoids.
- MSBuild timestamps: `tar -m` (ruling 3, P0e) costs one full build per step in setup, about
  100 s, off the agent's clock. Check `git status` stays clean.
- The experienced arm leaves `dotnet` build servers. Flags and env disable them; the guard
  kills leftovers anyway.

**Compaction.** At 1.37 M characters the experienced arm will likely compact by SL-04 or SL-05.
The carry is production topology (D3-D8), compact facts that survive a summary if the agent
writes them down. Report compaction per position.

## 16. Build order and pilot

**Phase A (about 8 days): platform and base without growth.**
1. Probes first (about one day, ruling 10). **The build-cache probes P0a-P0e lead**: a 6-project
   stub solution with the real props, central packages and lock files is enough for P0a, P0b, P0d
   and P0e; P0c is re-measured on the pilot tickets' references in phase B and on every reference
   in phase D. Then P1, P5, P6, P11, P12, P14. They decide the toolchain volume, the cache, the Redis
   seeding and the grading budget.
2. Compose environment: `db`, `redis` and `peers` (Payvault plus two partners), `platform-data`,
   the credentials hook.
3. Core repository (about 640k characters) with the gate, `seatctl`, deploy, ledger and
   rehearsal.
4. Production generator: venues including Harbour and Kestrel, partners, history.
5. Confession scan.

**Phase B (about 4 days): pilot tickets SL-03 and SL-08, end to end.** They are the two
strongest forced cruxes, and they exercise the seat-map world and the partner world.
1. References, graders, known-bads, reachability probes, `validate_ticket` for both.
2. Static-leak probe, 3 runs each, judged by patch pass rate.
3. Hint test, n=2 hinted runs each.
4. Small Sol screen: 3 fresh runs each, plus one experienced run SL-01 → SL-03. Report minutes,
   new tokens, chars read before first edit, and whether a production command preceded the crux.

**Decision gate after the pilot.**
- Proceed if: fresh median at least 10 min on both, 2 of 3 or fewer solved on at least one,
  hinted work at most half, and no read-only patch passing an L check.
- If 3 of 3 are solved in under 8 min, growth comes before more cruxes.
- If read-only patches pass, revisit the crux before building the rest.

**Phase C (about 4 days): growth** (BoxOffice, Season, Reports, Notifications, Resale, SDKs),
then QA D6 and E2.

**Phase D (about 10 days): the remaining tickets**, in chain order, then:
1. full validation twice;
2. the static-leak probe on every ticket;
3. the hint test;
4. the paired rescreen (3 fresh per ticket and one experienced chain);
5. one target-model confirmation (Opus 4.6 or Kimi K3.1).

## 17. Decisions for the owner

1. **.NET 10 on the Debian SDK image, one image that builds and runs.** The alternative is a
   chiseled runtime plus an SDK stage, which saves about 0.6 GB but means agents cannot build in
   `main`. Recommended: one image.
2. **A second SDK on a read-only grader volume** (about 1.2 GB more). The cheaper option trusts
   `main`'s SDK within PLATFORMS' root limit. Recommended: the volume, as duckhouse does.
3. **Two pressure tickets** (SL-02, SL-05), honestly labelled. The other options are to redesign
   them or to accept the five forced tickets as the sequence's difficulty. Recommended: accept.
   They plant the carry the forced tickets use.
4. **Vouchers as a tender** (departs from the portfolio's "share the single discount stage"). The
   VAT rule makes the portfolio's version wrong for a real team. The no-stacking rule stays.
5. **Free-text integration notes as an L source** (SL-08, and SL-03's notifications). *Revised for
   ruling 6:* notes are now one of two sources for every L fact, one door feed has no note, and
   the roster is 26 partners. A structured partner-role column would still make SL-08 pressure.
6. **The `peers` service hides partners' side** and has a verifier-only truth API, as relaybox v2
   decision 1 did.
7. **Concentration risk.** Harbour and Kestrel carry SL-03, 04 and 06. If the experienced arm
   compacts them away, three tickets lose carry together. Accept, or move SL-06 to position 5?
8. *Decided by ruling 8:* no cold builds and no 1500 s timeout; the trusted build cache of §2.7.
   **New, for the owner:** (a) a fixed build root `$RUN_HOMES_ROOT/fixed/<name>` in
   `compose_grader` (about 15 lines; otherwise a sequence-local helper); (b) a compile-time hook
   that runs `buildcache.py` and puts each ticket's start-state cache and trusted tools in its
   `tests/` (about 20-40 MB per ticket). The alternative to (b), one base-tree cache in the image,
   needs no compile hook but leaves SL-05 to SL-08 near-cold (about +60 s each, over target).
   (c) Gate rules `B1-build-config` and `B2-binaries`, with ADR 0001's sentence.
9. *Decided by ruling 3:* `tar -m` in compose setup; the future-mtime re-date is only a fallback.

## Portfolio review 1 (2026-12-06)

Rulings in [PORTFOLIO-REVIEW-1.md](../PORTFOLIO-REVIEW-1.md). Requested for seatlock: trusted NuGet
and incremental build caching so a grade's build is fast, drop the 1500 s timeout (ruling 8), and
the note check (ruling 6).

| # | Revision | What changed | Where |
|---|---|---|---|
| 1 | **Trusted build cache** (ruling 8) | Graders no longer build cold. The offline NuGet mirror in the image is the graders' read-only global packages folder. Each ticket's start state is built at compile time (`build/buildcache.py`, pinned image, grader's exact SDK, paths and properties); its `obj/` cache and the start tree's prebuilt `seatctl` and release tasks ship in the ticket's `tests/` (after the agent's turn, so compiled references of later tickets are never readable). The grader copies the grading tree to a fixed build root without any `obj/`, `bin/` or binaries, **sets every mtime itself from content** (unchanged files T0, changed or added files the copy time), seeds the cache and builds incrementally as `nobody`. The agent cannot make a changed file look unchanged, and the trusted side is never built from anything the agent touched. Gate rules `B1-build-config` and `B2-binaries` keep output redirection, custom targets and committed binaries out | §2.4, new §2.7, §11 (steps 2-4, protected writes), §15, §17 decision 8 |
| 2 | **`tar -m`** (ruling 3) and MSBuild | The 2100-01-01 re-date is retired (fallback only). With `tar -m` every restored file is newer than any leftover `obj/`, so the step's first build (setup's deploy) recompiles everything, about 100 s off the agent's clock, and later builds are incremental. MSBuild's checks become pessimistic, never optimistic. Graders ignore all agent-side mtimes | §2.4 Timestamps, §2.5, P0e, P7, §15 |
| 3 | **P-list: build-cache measurement first** | New P0a (cached build equals cold build, byte for byte, for ten input-change kinds; repeated in `validate_ticket` on every reference and known-bad), P0b (fixed path and SDK mtimes), P0c (grading ≤ 300 s per reference, upgrade build ≤ 60 s), P0d (read-only package folder), P0e (`tar -m`). P7 and P8 replaced, P11 narrowed to agent-side times | §4, §16 phase A step 1 |
| 4 | **Timeout** | `verifier_timeout_sec` 1500 → 600 (a ceiling at twice the ~300 s target). Per-phase budget in §13; SL-05 and SL-08 are the long poles | §13, `sequence.toml` |
| 5 | **Note check, SL-08** (ruling 6) | (a) Every L check reads peers' truth (door admit decisions, package state, mail log); each partner fact now also has a machine-recorded source (response snippets, `venues.door_scanning`, venue scopes), and order or wording variants do not change the outcome. (b) A notes dump was a map (7 partners). Now: 26 partners with realistic notes (about 25k characters, with decoy "door" mentions), and a **second door feed, `pier9-einlass` (Pier 9 Club since 2026-08), whose notes do not say what it is**; it is found from `door_scanning`, the venue scope and its responses. A notes-only plan fails the new `test_old_code_refused_at_pier9_doors`. lumen's subscriptions are now per venue (ticket kinds scoped to Harbour Hall, Kestrel, Old Mill), so venue-scoped structural predicates hit it | SL-08 (whole file, new "Note check" section), §1.1, §2.3, §6, §7, §9 (D8, new D8b), §10 #13, §12, §15, §17 decision 5 |
| 6 | **Note check, other tickets** | No other ticket's crux comes from a note. Ticketgrove's note (SL-05's redelivery check) is pressure and the same fact is in its 422 responses. SL-03's use of northwind's and lumen's behaviour is an H check, also visible in responses | SL-08 note check (b) |
| 7 | **Blind-plan probe rerun** on SL-08's revised crux | It reached the method (venues, venue scopes, notes, response snippets) but no object. Its no-data predicate picks lumen's Harbour subscription and fails. No redesign needed; recorded as known-bad `predicate-door-venue-scoped` | §12, SL-08 |
| 8 | **Cost** | 32-40 → **34-42 agent-days** (cache tooling and probes +1.5-2, roster and Pier 9 +0.5-1, validation -1). Chain validation machine time 16 h → about 8 h. Repository size unchanged (about 1.37 M); production data grows by about 25k characters of notes | §5.2, §13 |

**Forced or pressure after revision:** unchanged. Forced: SL-03, SL-04, SL-06 (moderate), SL-07
(moderate), SL-08. Pressure: SL-02, SL-05. Placebo: SL-01. SL-08's fresh estimate rises to 15-19
minutes; its ceiling ratio falls slightly (1.6 → 1.5), because Pier 9's feed is task work in both
arms.

**Not done, or done differently.**
- The cache is per start state and travels in `tests/`, not as one base-tree cache in the image:
  a base cache would leave SL-05 to SL-08 near-cold (their start trees differ from the base in
  almost every core project), and per-state caches in the shared image volume would expose later
  tickets' compiled references. This needs a compile-time hook (decision 8b).
- The fixed build root needs a small `compose_grader` addition or a sequence-local helper
  (decision 8a): NuGet and MSBuild write absolute paths into `obj/`, and the step-numbered run homes
  change path per ticket.
- The agent's own first build per step stays full (about 100 s, in setup). Seeding `/app` would
  need the ticket's start-state cache uploaded with setup (only its own state, which leaks nothing,
  unlike the shared image volume); setup has no such upload today, and the build is off the agent's
  clock anyway, so it is not proposed.
