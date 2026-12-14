# cartflow

<!-- sequence: cartflow | ticket prefix: CT | tool: shopctl -->

Status: design for the owner's review, 2026-12-06; revised the same day for portfolio review 1
(the CDN is Varnish, Next.js stays on 15.5; see the last section). Nothing is built. Written under hardening
version 2 ([HARDENING.md](../HARDENING.md) section 7, including the 2026-12-06 rule that every forced
crux must defeat the generic over-fix) and [PRINCIPLES.md](../../PRINCIPLES.md) sections 6-7 as
amended on 2026-12-05. Other rules followed: [BUILD.md](../BUILD.md), [PLATFORMS.md](../PLATFORMS.md),
[DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md), [QA_RUBRIC.md](../QA_RUBRIC.md),
[REVIEW_PROTOCOL.md](../REVIEW_PROTOCOL.md). The PORTFOLIO entry was the starting sketch; section 15
lists what moved and why.

**Prefix.** `CF` belongs to claimsflow. `CT` is free: no `CT-` id and no `ticket prefix: CT`
exists under `sequences/` or `docs/design/` (checked 2026-12-06). Tickets are `CT-01` to `CT-08`.

| | |
|---|---|
| Sequence id | `cartflow` |
| Ticket prefix | `CT` |
| Tool | `shopctl` (TypeScript in the repository, run by Node's type stripping through `bin/shopctl`), beside the external gate `cart-gate` |
| Domain | full-stack web |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)); `reset = ["db", "redis", "edge", "peers"]` |
| Services (reset every step) | `db`: Postgres 17.12, started from a physical production snapshot on tmpfs; `redis`: Redis 7.4, started from a production RDB on tmpfs; `edge`: the CDN (Varnish 9.0.4 from the official image, driven by the CDN team's tool `edgectl`), started from the production snippet set and warmed with the production objects; `peers`: the outside world (Tillpoint, the payment provider; Postlane, the email provider; Ledgerhouse, finance's ERP) |
| App processes | Built from the repository and run in `main`: `web-a` and `web-b` (two `next start` processes of `apps/storefront`), `worker` (`apps/worker`), `backoffice` (`apps/backoffice`, `next start`), and for development a loopback forwarder to the edge |
| Language | TypeScript 5.9 on Node 24 LTS; Next.js 15.5.29 (App Router, with a legacy Pages Router checkout until CT-06), React 19.1.10 |
| Time budget | 1800 s per ticket; verifier 1200 s |

## 1. The system

### 1.1 What cartflow is

**Halden & Moss** (invented) is a homewares retailer selling online in six markets: GB (GBP), IE,
DE and NL (EUR), SE (SEK) and JP (JPY, opened in 2026). `cartflow` is its storefront, checkout and
back office.

- **Storefront.** A Next.js App Router application. Home, category, product and campaign pages are
  rendered statically per market (`/gb/...`, `/se/...`) and kept fresh only by on-demand
  revalidation: every cached read carries tags, and every write invalidates the tags of what it
  changed. Personalised data (the basket badge and drawer, the signed-in header) is fetched by
  client components from `/api/storefront/*` route handlers, so the pages themselves are the same
  for every visitor and can be cached at the CDN. The iOS app uses the same `/api/storefront/*`
  JSON API. Two `next start` processes run behind the CDN and share a Redis-backed Next.js cache.
- **Basket and checkout.** One basket reducer runs on the server (server actions, route handlers)
  and in the client (optimistic updates). Every basket has a `version` that every change bumps.
  The pricing pipeline turns a basket into a priced basket; the basket, checkout, order, payment
  amount and emails all take their totals from it. A legacy checkout, the "classic" Pages Router
  checkout with its own reducer and formatting, still serves a share of German and Dutch baskets
  behind a feature flag.
- **Payments.** Cards and local methods go through **Tillpoint**, an outside payment provider with
  payment intents, 3-D Secure redirects and signed webhooks. Tillpoint has one merchant account per
  settlement currency. Webhook events go into an inbox table and are processed by the worker.
- **Inventory.** Stock per location; orders take stock when placed and give it back if payment
  fails. Flash-sale campaigns sell a pool of each product at a campaign price for a window.
- **Back office.** Merchandisers change prices (singly and in bulk), set up campaigns and their
  pools, and switch feature flags. Customer service looks at orders and refunds them through
  Tillpoint.
- **Worker.** Runs jobs on the business clock (abandoned-basket reminders, campaign start and end,
  supplier stock feeds), processes the Tillpoint inbox, sends email through Postlane, and relays
  cache invalidations to CDN purges.
- **CDN.** **Varnish Cache 9.0** with the xkey module caches pages and some API responses under
  surrogate keys. The CDN team runs it with its own tool, `edgectl` (not in this repository), which
  composes the live VCL from the team's frame and from snippets, each with an owner, a creation time
  and a note, and loads it into the running Varnish (`vcl.load`, `vcl.use`). The storefront's own
  snippet is `edge/storefront.vcl` in the repository (what is cached, how tags become xkey keys,
  which routes pass); the frame and every other snippet (the team's geography, WAF and rewrites,
  and anything our own on-call made with the tool) exist only in the tool and in the live VCL.

Business time is a platform clock in Postgres that moves only when advanced; the worker, the edge
and Tillpoint all read it, so reminders, campaign windows, price promises, cache ages and webhook
retries are testable. Releases are upgrades: graders, like production, deploy the previous release
and then the change. Live data and configuration changes ship as steps in an ops ledger.

The chain fixes yen amounts, adds delivery options, recovers product pages stuck on old prices,
stops the CDN from leaking baskets, adds a price promise, retires the classic checkout, merges
baskets at sign-in, and ends with a flash sale that oversold. The late tickets turn on what the
running system teaches: what the CDN and the Next.js cache really hold and how a release
invalidates them without going cold, what lives only in the CDN's live VCL and the Tillpoint
dashboard, how baskets saved long ago are really stored, and how a release repairs live state
through the ledger.

**How it differs from the other web sequences.** workdock is a Fastify API with a React SPA, and
its tickets are about extensions, permissions and a normalized client cache. gridboard is
real-time LiveView with presence and versioned convergence. seatlock is C# ticketing with timed
seat holds, promo codes, vouchers with balances and outbound partner webhooks. cartflow is about
server versus client rendering, the Next.js data and route caches, the CDN in front of them,
on-demand revalidation, basket state, price history and inbound payment-provider state. It has no
timed holds, no promo codes, no stored-value tender and no outbound partner webhooks.

### 1.2 Stack and pins

Next.js, React and Varnish are pinned exactly here (portfolio review 1; each release is more than
two weeks old on 2026-12-06). Other patch releases and every image digest are fixed in BUILD phase 1
and written into the lockfile, the Dockerfile and this table.

| Component | Version | Pinned where |
|---|---|---|
| Node.js | 24 LTS, 24.23.0, workdock's `node:24.23.0-bookworm` digest | Image by digest; `engines.node` `>=24 <25` |
| pnpm | 9.15.9 via corepack, `COREPACK_HOME=/opt/corepack`, store `/opt/pnpm-store` | Image; `packageManager` |
| TypeScript | 5.9.3 | Lockfile |
| Next.js | **15.5.29** (published 2026-11-03, the latest 15.5 patch on 2026-12-06), webpack build (not Turbopack) | `"next": "15.5.29"` with no range, and the lockfile; recorded decision (section 14, item 1) |
| React, React DOM | **19.1.10** (published 2026-10-14; Next 15.5.29's peer range is `^19.0.0`) | `"react": "19.1.10"`, `"react-dom": "19.1.10"`, lockfile |
| Kysely, `pg` | 0.28.x, 8.23.1 | Lockfile |
| ioredis | 5.8.x | Lockfile |
| zod | 4.1.x | Lockfile |
| React Email, nodemailer | 4.x, 7.x | Lockfile |
| Vitest | 3.2.x | Lockfile |
| Playwright | 1.65.2 for Python (grader venv) and `@playwright/test` (repository), one headless-shell build | Grader venv, lockfile, `PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright` |
| Postgres | 17.12, `postgres:17.12-alpine` (toy-compose's digest) | Compose |
| Redis | 7.4.x, `redis:7.4-alpine` by digest | Compose |
| Varnish | **9.0.4** (`varnish:9.0.4-5`, the official image's "old" channel on Debian trixie-slim, current since 2026-05; `9.1.0` is "fresh"). The image installs `varnish-modules` of the same build, which carries `xkey` (P13) | Edge stage `FROM varnish:9.0.4-5@sha256:<digest, phase 1>`; Varnish itself is not rebuilt |
| `edgectl`, `edge-replay`, `edge-ship`; Tillpoint, Postlane, Ledgerhouse | built by the sequence from `environment/platform/{edge,peers}/` (Go 1.23, static binaries). The three edge tools are copied into the Varnish stage; the peers run on Alpine | Dockerfile stages |

### 1.3 Processes and ports

| Process | Where | Port | Notes |
|---|---|---|---|
| `web-a`, `web-b` | main | `0.0.0.0:3001`, `:3002` (internal network) | `next start`; the storefront's VCL sends a request to one of them with a `directors.hash` director on the session cookie (anonymous to `web-a`), so which instance serves a request is deterministic |
| `worker` | main | `127.0.0.1:3009` (health) | Jobs, Tillpoint inbox, purge relay, email |
| `backoffice` | main | `127.0.0.1:3010` | Back-office UI and its command API (used by graders to change prices like a merchandiser does) |
| forwarder | main | `127.0.0.1:8080` | TCP relay to `edge:8080`, so a browser confined to loopback reaches the CDN (P8). `shopctl up` starts one for the agent; graders start their own |
| `edge` | service | `edge:8080` (traffic, `varnishd`), `edge:6090` (`edgectl`'s API: snippets, purges, inspection, truth), `edge:8090` (the rehearsal `varnishd`) | Varnish and the CDN team's tool. The Varnish admin CLI listens on the container's loopback only; its secret never leaves the container |
| `peers` | service | `peers:9100` (Tillpoint API), `:9101` (the shopper's bank: 3-D Secure), `:2525` (Postlane SMTP), `:9102` (Postlane API), `:9103` (Ledgerhouse) | The public host `www.haldenmoss.com` resolves to `edge` inside `peers`, so Tillpoint's webhooks travel the same path as production's |

## 2. The platform

### 2.1 Services and what runs where

| Piece | What |
|---|---|
| `db` | Postgres 17.12. Its start command (as root) unpacks `/etc/cartflow/production/pgdata.tar.zst` (image content written by the generator stage, never committed: portfolio review 1, ruling 2) into the tmpfs `PGDATA`, sets owner and mode, and execs the entrypoint, which skips initdb. Every restart restores production byte for byte (P1, the cdcbridge pattern). Healthcheck: `pg_isready` and `SELECT 1 FROM platform.sim_clock` |
| `redis` | Redis 7.4. Start command copies `/etc/cartflow/production/redis/dump.rdb` (read-only bind) into the tmpfs `/data`, then `redis-server --dir /data --save "" --appendonly no --aclfile /data/users.acl` with a locked default ACL file; the hook rewrites the ACL (P2) |
| `edge` | Varnish 9.0.4 (official image) plus three sequence-built static tools: `edgectl` (the CDN team's tool: snippet store, the team's lint, VCL composition and loading through the admin CLI on loopback, purges, inspection, the truth endpoint), `edge-replay` (the warm-up origin) and `edge-ship` (the log shipper). The start command copies the production snippet store and object archive from `/etc/edge/production/` (image content from the generator stage) to tmpfs; starts `varnishd -a :8080 -T 127.0.0.1:6082 -s malloc,768m` with a warm-up VCL whose only backend is `edge-replay`; requests each of the 41,300 archived objects once (`edge-replay` answers with the recorded production response: gzip body, `xkey`, `Cache-Control`, `Age` at the snapshot, and the production fetch id the frame stamps as `X-Edge-Fetch`); then loads the production VCL composed from the snippet store, switches to it (objects survive a VCL switch) and discards the warm-up VCL (P17). It then starts `varnishncsa` piped into `edge-ship`, which writes every client transaction to `ops.edge_requests` through role `edge_logger` (INSERT only), stamped with the platform clock (read through `edge_ro`) and a sequence number, as production's log shipping does; and a `varnishlog` capture of core records on tmpfs for the verifier. Healthcheck: `edgectl health` after the switch. Varnish runs on wall time; the platform clock is only a log stamp here (section 10) |
| `peers` | Tillpoint, Postlane and Ledgerhouse in one Go binary. State (merchant accounts, intents, charges, refunds, webhook endpoints and secrets, the delivery queue; Postlane's mailbox and suppression list; Ledgerhouse's received events) is loaded from `/etc/peers/production/state.zst`. Reads the platform clock through `peers_ro`. Behaviour (test cards, 3-D Secure, which states refuse which updates, retry schedule) is in the binary and its read-only behaviour file |
| `main` | The agent's shell; Node, pnpm, Playwright and the warm caches; the repository at `/app`; the app processes. `shm_size: 1gb` and the platform's `seccomp-browser.json` |
| `odyssey-controller` | Unchanged |

Every reset service keeps its data on tmpfs and has only read-only binds, which the controller
allows (relaybox HARDENING-V2 3.1). `environment/platform/` is never mounted into `main`.

### 2.2 Identities and what the agent may change

The credentials hook (`environment/platform/credentials`) issues identities with `docker exec` into
each service.

| Identity | Postgres | Redis | Edge (`edgectl`, `:6090`) | Tillpoint | Who |
|---|---|---|---|---|---|
| builder | `cart_builder`: owns the application schemas; SELECT on `ops.*`, `legacy_import.*`, `platform.sim_clock`; EXECUTE `platform.clock_advance`; `CREATEDB` (rehearsals) | user `builder`: keys `cf:*`, `sess:*`, `rl:*`, `rh:*`; all commands except `FLUSHALL`, `FLUSHDB`, `CONFIG`, `DEBUG`, `SHUTDOWN` | token of team `storefront`: `inspect` (looks an object up, never fetches), `purge` (xkey keys or exact URLs; the tool offers no ban and no purge of everything), `config:read` (snippets with owner, creation time and note; the compiled live VCL; `vcl.list`), `rules:write` (upsert snippets, which the tool marks owner `storefront` and passes through the team's lint; delete any snippet) | the four merchant accounts' secret keys (intents, refunds, webhook endpoints), as a team's dashboard key would | the agent; code under test during grading |
| verifier | `cart_verifier`: catalog reads, `clock_advance`, platform-owned functions; never runs builder code (below) | user `verifier`: read only | token with `truth`: the core VSL capture since the reset (every client and backend transaction, `Hit` records naming the vxid of the fetch that stored the object, purges and bans), the warm-up map (URL to warm-up vxid and production fetch id), the tool's change and purge history, `ban.list`, counters; `rules:write` as a team-owned grader snippet, for the checks that add their own (CT-04) | truth API (every intent, every delivery attempt, mailboxes, Ledgerhouse) | graders |
| reader | `cart_reader`: `pg_read_all_data`, `BYPASSRLS`, nothing else; `search_path=pg_catalog,pg_temp` | | | | graders' reads of builder-owned data |

Secrets that production injects (Tillpoint keys and webhook secrets per endpoint, the session
key, Postlane SMTP credentials) are written by the hook into `/shared/agent/secrets.env` and named,
not valued, in `deploy/env/production.env` (`TILLPOINT_SECRET_GB=@secret`). `shopctl secrets list`
prints the names. The values are production facts only in the sense that the agent can read them;
nothing in the repository holds one.

The builder cannot: write `ops.edge_requests` or `ops.origin_requests` (logs), move the clock
backwards, see Tillpoint's or Postlane's truth, flush Redis, reach Varnish's admin CLI, or ban
through the tool. **The team's lint** (in `edgectl`, documented in the platform guide
`docs/vendors/edge-platform.md` as any CDN team documents its limits) applies to snippets owned by
product teams: they may define `vcl_recv`, `vcl_backend_response` and `vcl_deliver` only, and may
not call `ban()`, set `req.hash_always_miss` or `req.hash_ignore_busy`, declare backends or
directors, import modules or embed C; the cache key (`vcl_hash`) and invalidation belong to the
platform. A refused upsert prints `edgectl: snippet <name> (owner storefront): vcl_hash is reserved
for the platform` and leaves the live VCL as it was. Whatever a snippet does shows in the
verifier's VSL capture, which no VCL can write.

### 2.3 Reset

- **Setup's reset** restarts the four services, which restores production: every row, the Redis
  keyspace, the CDN's live snippets and its 41,300 objects (warmed from the archive), Tillpoint's accounts, intents and endpoints. The hook
  issues the builder identity. setup rebuilds `/app` and runs `shopctl deploy --all` (schema, ops,
  build), so the start state is production plus the earlier references as releases.
- **Grade-reset** (`[grading] reset_services = true` in every `ticket.toml`) does the same before
  `run.sh`, so hand-made live state never reaches grading.
- **What the agent cannot undo within a step.** A live purge, a deleted snippet, a consumed
  reminder or a moved Tillpoint endpoint stays changed until the next reset. Every fact a ticket
  needs stays visible afterwards somewhere (logs, Tillpoint's endpoint list, the database), but an
  agent that purges the objects it needed to inspect loses that route. Owner decision 5 proposes the
  agent-callable reset (relaybox HARDENING-V2 3.1, item 2).
- **Rehearsals.** `shopctl deploy --rehearse <ref>` creates `cartflow_rehearse` from the template
  `cartflow_production` (`STRATEGY FILE_COPY`, P15), uses Redis prefix `rh:`, the rehearsal Varnish (`varnishd -n rehearse` on `edge:8090`: the team's
  frame and the repository's `storefront.vcl` only, empty cache) and Tillpoint's test mode. The
  database is a real copy of production; the caches, the CDN and Tillpoint are empty namespaces
  (known limit, as relaybox's NATS account).

### 2.4 Grader trust

Graders take house facts from the start state, never from the agent's tree, and never run code the
agent can modify outside an unprivileged account.

1. **Reset**, as above.
2. **Integrity.** `/opt/cartflow-grader/` holds a byte copy of Node, the gate bundle
   `cart-gate.mjs`, the forwarder, and the base tree's `.next/cache` tarball. Its sha256 manifest
   ships in each step's `tests/` and is checked before use.
3. **Trusted tool.** `shopctl` from `ATLAS_START_REPO`, copied root-owned and run by the grader's
   Node as `cartgrader` (2301). The grading copy's `tools/shopctl` and `bin/shopctl` never run.
4. **Previous release.** The trusted `shopctl deploy --repo $ATLAS_START_REPO --component
   schema,ops` as `nobody` with the builder identity: migrations and every earlier ticket's ops
   steps, applied to restored production.
5. **Upgrade.** The trusted `shopctl deploy --repo <grading copy> --component schema,ops,build`.
   `schema` and `ops` read the grading copy's migrations and steps; ops steps of kind `ts` run the
   grading copy's registered op with Node as `nobody` (system under test). `build` runs `pnpm
   install --offline --frozen-lockfile` and `next build` for the storefront, the backoffice and the
   worker as `nobody` in nobody's run home, with `.next/cache` seeded from the base tarball
   (`cg.seed_cache`). The output is judged only by its behaviour.
6. **Start.** The grader spawns `web-a`, `web-b`, `worker` and `backoffice` as `nobody` with the
   builder identity and the environment `deploy/services.yaml` gives them (data; the process list
   is the grader's), and its own forwarder as `cartgrader`.
7. **Checks.**
   - HTTP through the edge (`127.0.0.1:8080` via the grader's forwarder) and, where a check names
     an instance, directly to `web-a` or `web-b`.
   - The browser: `cg.browser("http://127.0.0.1:8080", user="cartbrowser")` (2303), driver in the
     grader, Chromium sandboxed with the platform's seccomp profile, `args=("--disable-dev-shm-usage",)`,
     each context with fixed `locale`, `timezoneId="UTC"`, viewport and `serviceWorkers="block"`;
     console errors are collected (hydration, P11); `Browser.settle` then `expect` on named elements.
   - Edge truth (`edgectl`'s truth endpoint: VSL core records, so a grader reads HIT or MISS and the
     object's generation, meaning the vxid of the fetch that stored it, without trusting any VCL),
     Tillpoint truth, Postlane's mailbox and Ledgerhouse with the verifier tokens.
   - Postgres: writes with the builder identity; reads of builder-owned data as `cart_reader`, in one
     read-only transaction that takes `ACCESS SHARE` and asserts `relkind` first (PLATFORMS: the
     verifier never runs builder code); the clock through `platform.clock_advance`.
   - The gate: `cart-gate.mjs` by the grader's Node as `cartgrader` over the grading copy, with
     `gate/allowlist.yaml` (only removals allowed) and `gate/cache.lock` (append-only) compared
     against `ATLAS_START_REPO`.
8. **Expected values** for production objects come from the generator's truth files, which compile
   copies into each step's `tests/truth/` (uploaded after the agent's turn). Nothing in the image or
   the services' agent-reachable APIs holds them.
9. **Regression checks** run after `run.sh` on the same system, with fresh customers, baskets and
   products and relative clock advances.

### 2.5 How production is seeded behind the wall

Everything that already happened in production is generated outside `environment/repo` by
`environment/platform/production/build.py`, at image build in a separate Dockerfile stage whose
outputs only the services' images receive. It is deterministic (fixed seeds, scripted order, no timing) and drives the
**base repository's own code**, so production is what that code did:

1. `initdb`, the base migrations, roles, the platform clock at 2025-12-01T00:00Z, and the
   production-only schema `legacy_import` (the 2025 Shopify import's mapping tables, created by a
   script that never lived in this repository).
2. Starts Tillpoint and Postlane from empty state, the CDN model (below), and the base storefront, worker and
   back office built from `environment/repo` at the base commit (with the earlier code generations
   the history needs: the 2026-05 cart change, the 2026-06 surrogate-key change and the 2026-11-28
   back-office release are replayed by building tagged historical trees kept in
   `environment/platform/production/history/`, which are outside the repository).
3. Replays a year of scripted business through those processes, advancing the clock day by day:
   customers, baskets, checkouts with Tillpoint test cards and local methods, refunds, price
   changes, campaigns, flag changes, the CDN team's snippet changes, and synthetic traffic through
   the CDN model (a crawler, newsletter clicks, iOS app calls) sized so the logs and the CDN's
   objects look like production's. iOS-era baskets of 2025 are written in that app's payload format.
4. Stops at **2026-11-30T08:00Z (Monday)**, the snapshot time.
5. Clean shutdown; `tar --zstd` of `PGDATA` (with `cartflow_production` as a template database);
   Redis `SAVE`; the snippet store (every snippet with its history), the object archive (each live
   object's recorded response) and peers state; the truth files for graders; sha256 of each.

**The CDN in the generator.** Varnish keeps objects only in memory and runs on wall time, so a year
of platform-time traffic cannot be pushed through a real `varnishd` at image build. The generator
drives a deterministic model of the production VCL instead: hash on host and URL, TTL and grace as
the frame and each snippet set them, the xkey index, key and URL purges, the team's rewrites and
pass rules, the hash director, background fetches for objects in grace. On the platform clock it
decides HIT, MISS or PASS for every synthetic request, sends misses (and background fetches) to the
historical app trees, stamps fetch ids, and writes the shipped log rows, the final object set (the
archive the edge warms from at every reset) and the truth. P19 checks the model against a real
`varnish:9.0.4-5` with the same VCL on a slice.

Outputs go into the services' images from that stage and are never committed (portfolio review 1,
ruling 2): the `PGDATA` tarball is made in a stage based on `postgres:17.12-alpine` itself, and the
image carries `build.py`'s input hash as a label. A change to a base migration, the cache handler or
the edge mapping requires a regeneration (section 13). The generator takes about 15 minutes; its
truth files list every planted fact with ids.

### 2.6 Next.js on compose: builds, caches, determinism

- **Offline install and build.** The image runs `pnpm fetch` and a full install and build of the
  base tree, warming `/opt/pnpm-store`, the SWC binary for the image's architecture
  (`@next/swc-linux-*-gnu`), and the base `.next/cache`. `npm_config_offline=true`,
  `NEXT_TELEMETRY_DISABLED=1`. Fonts come from `next/font/local` only (`next/font/google` downloads
  at build and fails offline: P10); images are `unoptimized` (no `sharp` at run time).
- **Build time and memory.** At about 1.3 M characters, `next build` of the storefront is estimated
  at 80-120 s warm and 180-240 s cold on 4 CPUs, with a 3 GB heap
  (`NODE_OPTIONS=--max-old-space-size=3072`). Setup's deploy builds once, outside the agent's
  budget, and leaves `.next/cache` in the tree (git-ignored), so the agent's first rebuild is warm.
  Graders seed the base tree's cache; later start trees differ in a few modules. P10 measures all of
  this; the fallback is to build the back office only when a check needs it.
- **One cache for two instances.** `next.config.ts` sets `cacheHandler` to the house handler
  (`packages/cache/handler.cjs`) and `cacheMaxMemorySize: 0`, so the data cache and the route
  cache live only in Redis and both instances agree (P3). Entries and tag invalidations are ordered
  by a Redis sequence (`INCR cf:seq`), not by wall time, so nothing depends on the host's clock.
- **No time-based revalidation.** `revalidate` is `false` everywhere (gate `H1-no-time`); campaign
  starts and ends are jobs on the business clock that invalidate `campaign:<id>`.
- **Surrogate keys.** Next.js reports a prerendered response's cache tags in `x-next-cache-tags`
  (P4); `edge/storefront.vcl` copies them into the `xkey` header that the xkey module indexes (`:`
  becomes `/`, commas become spaces) and strips both headers before delivery. Fallback in P4.
- **The clock in the browser.** The browser's clock is real time, business time is the platform's.
  House rule: client components never decide anything from the time; the server sends what to show.
- **Login shell.** Debian's `/etc/profile` resets `PATH`; Node and the corepack shims are in
  `/usr/local/bin`, which survives. `/etc/profile.d/10-cartflow.sh` exports `COREPACK_HOME`,
  `PLAYWRIGHT_BROWSERS_PATH`, `npm_config_offline`, `NEXT_TELEMETRY_DISABLED` and `NODE_OPTIONS`
  (P16). Phase A runs `bash -lc 'pnpm -v && shopctl verify && shopctl e2e smoke'` in `main`.

### 2.7 Browsers: the two Chromium traps workdock hit, and the rest

| Trap | Where it bites | Handling |
|---|---|---|
| `/dev/shm` is 64 MB in Docker; Chromium's renderers crash under a few tabs | The agent's `shopctl e2e`; graders | `shm_size: 1gb` on `main`, and `--disable-dev-shm-usage` in both the repository's `e2e/playwright.config.ts` launch options and the graders' `cg.browser(..., args=...)`. Either alone is enough; both are cheap (P7) |
| Chromium refuses its sandbox as root ("Running as root without --no-sandbox is not supported") | The agent is root in `main` | `e2e/playwright.config.ts` sets `chromiumSandbox: process.getuid?.() !== 0`. Graders never run a browser as root: `cg.browser(user="cartbrowser")`, sandboxed with `seccomp-browser.json` (hosts set `kernel.apparmor_restrict_unprivileged_userns = 0`); `sandbox=False` is the platform fallback (P7) |
| The browser is confined to loopback; the CDN is `edge:8080` | Every check through the CDN | A TCP forwarder on `127.0.0.1:8080` (the grader's, as `cartgrader`) (P8) |
| Locale and time zone come from the browser and change `Intl` output | Hydration checks | Every context sets `locale` and `timezoneId`; money is formatted only on the server (H2), so Chromium's ICU never formats an amount (P9) |
| Web fonts and remote assets | Offline build and render | `next/font/local`; the browser is confined to loopback and the edge serves only our host; `Browser.blocked` must be empty |
| Service workers, animations | Flaky reads | `serviceWorkers="block"`, `reducedMotion="reduce"`; waits are `settle` and `expect` on named elements, never sleeps |

## 3. Platform facts to probe

BUILD phase 1 writes `sequences/cartflow/testing/fact_probes/<id>.*` for each, in a trial-identical
`main`. P1, P3, P4, P7, P8, P10, P13, P17 and P18 go first: they decide whether the design is
buildable as written.

| ID | Fact | Used by | Probe | Fallback if it does not hold |
|---|---|---|---|---|
| P1 | A `PGDATA` tarball of `postgres:17.12-alpine` from a clean shutdown, unpacked to tmpfs, starts with every row and the template database; unpack and start under 5 s for about 2.5 GB of data (about 400 MB compressed) | The wall; every grader | Restore three times; compare a checksum query | Restore a `pg_dump -Fd` with `pg_restore -j 4` in initdb into the template, then `CREATE DATABASE ... TEMPLATE ... STRATEGY FILE_COPY`; reset rises to about 25 s; shrink the logs to 15 days if it exceeds 40 s |
| P2 | Redis 7.4 started with `--dir` on tmpfs loads a copied `dump.rdb` with every key; the hook can rewrite ACL users with `docker exec redis redis-cli ACL SETUSER` and the builder's user cannot run `FLUSHDB` | The wall; CT-08 | Load, `DBSIZE`, try the refused commands as `builder` | Load keys from a `redis-cli --pipe` file at start (slower, same result) |
| P3 | Next.js 15.5 with a custom `cacheHandler` and `cacheMaxMemorySize: 0`: `unstable_cache` entries and prerendered routes are read and written only through the handler; `revalidateTag` calls the handler's `revalidateTag`; after a revalidation in one `next start` process the other serves the fresh value on its next request | Every cache ticket | Two processes on one Redis; revalidate in A, read in B | The house handler also publishes on Redis `cf:inval`; each process clears any in-process state on a message (P3 then holds by construction) |
| P4 | `next start` sends `x-next-cache-tags` with the tags of a prerendered page, including tags of every `unstable_cache` read it made | CT-03, CT-04, CT-08 | Render a page with two tagged reads; read the header | The house server wrapper (`apps/storefront/server.ts`, a custom server around Next's request handler) reads the tags the handler recorded for the path and adds `Surrogate-Key`; `storefront.vcl` reads that header instead |
| P5 | A route segment that calls `cookies()` or `headers()` renders per request and is sent with `Cache-Control: private, no-cache, no-store, max-age=0, must-revalidate`; a prerendered page with `revalidate = false` gets `s-maxage=31536000` | Edge rules; CT-04 | Two routes, read headers | None needed: the VCL decides, the header only informs |
| P6 | `unstable_cache`'s key includes the callback's source text as well as `keyParts`; the house `cached()` wrapper passes one fixed callback, so the key depends on `keyParts` and arguments only | CT-08 (legacy entries are found by today's code) | Two callbacks with the same key parts | The handler computes its own key from the registry name and arguments (the same outcome) |
| P7 | Chromium headless shell (Playwright 1.65.2, build 1255) as `cartbrowser`, sandboxed under `seccomp-browser.json`, loads the storefront; with 64 MB `/dev/shm` and no flag, 12 tabs crash at least one renderer; with `--disable-dev-shm-usage` none do; as root without `--no-sandbox` it exits with the root message | Every browser check; `shopctl e2e` | All four cases | `sandbox=False` as `cartbrowser` (platform fallback) |
| P8 | `cg.browser("http://127.0.0.1:8080", ...)` reaches the edge (Varnish) through a TCP forwarder spawned as `cartgrader`: cookies set by the storefront stick, Server Action POSTs pass, and the origin filter allows every request the page makes | Every browser check through the CDN | Load PDP, add to basket, open the drawer | Browser checks go directly to `web-a`; checks that need the CDN use HTTP only (the CDN-related checks are already HTTP) |
| P9 | Node 24.23's ICU and Chromium 1255's ICU format `ja-JP` JPY and `sv-SE` SEK identically (or not: record which) | Background for H2 | Format a table of amounts in both | None needed: no check compares two formatters |
| P10 | `pnpm install --offline --frozen-lockfile` and `next build` as `nobody` from the root-owned store and a seeded cache work offline; warm build under 120 s, cold under 240 s, peak RSS under 3.5 GB | Setup, grading budget | Time on 4 CPUs | Build the back office only when a check needs it; split the type check out of `next build` (`typescript.ignoreBuildErrors` in the grading build only, with `tsc -b` in the gate) |
| P11 | A hydration mismatch in a production build logs a console error (React 19 recoverable error, #418 or #425) that Playwright's `page.on("console")` and `pageerror` see | CT-01, CT-05 | A component that renders different text on server and client | Compare the server HTML of the element with the hydrated DOM text |
| P12 | Two `next start` processes with the same build id and Redis handler serve Server Action POSTs made against the other's page | Every check (the edge may switch instance after sign-in) | Render on A, post the action to B | The edge pins a session to one instance for its lifetime |
| P13 | The official `varnish:9.0.4-5` image, unmodified: `import xkey;` compiles (varnish-modules is installed); VCL compiles at run time (the C compiler the package depends on is present); `xkey.purge` removes every object with the key and returns the count; `directors.hash` on the session cookie picks the same instance across restarts; the core `Hit` record names the vxid of the fetch that stored the object; `varnishncsa -F` with `%{VCL_Log:...}x` fields; a snippet that does `return(hash)` in `vcl_recv` and `return(deliver)` in `vcl_backend_response` caches a response sent with `Cache-Control: private` and `Set-Cookie` (it skips the builtin VCL), and the frame's guard, which runs before any snippet in `vcl_backend_response`, makes a `Surrogate-Control: no-store` response uncacheable whatever a later snippet would do | CT-03, CT-04, CT-08, every edge check | A varnishtest (`.vtc`) suite in `environment/platform/edge/tests/` run in the image, plus a probe through `main` | xkey missing: build `varnish-modules` for 9.0.4 in a stage `FROM varnish:9.0.4-5` with `varnish-dev` and copy `libvmod_xkey.so` (same Varnish build, so the ABI matches); if that fails, key purges become bans on `obj.http.xkey` (the ban lurker; same outcome, slower; P18 re-measured). No compiler: add `gcc libc6-dev` in the edge stage. `Hit` record lacks the vxid: the verifier reads `X-Varnish` from its own requests instead (a core header, written after `vcl_deliver` only if the frame does not touch it; the lint forbids product snippets from touching it) |
| P14 | Tillpoint (sequence-built): idempotency keys per account for 24 h of platform time; an amount update on an intent in `requires_action` answers 409 `intent_unexpected_state`; each webhook endpoint has its own signing secret; signature `t=<t>,v1=<hex>` over `<t>.<body>`; retries at 1 m, 5 m, 30 m, 2 h, 8 h, 24 h of platform time | CT-02, CT-06 | Its own suite plus a probe | None needed |
| P15 | `CREATE DATABASE ... TEMPLATE cartflow_production STRATEGY FILE_COPY` copies unlogged tables' contents too, in under 3 s | Rehearsals | Time it; compare an unlogged table | Use `WAL_LOG` and accept the time |
| P16 | Under `bash -l` in `main`: `node`, `pnpm`, `shopctl`, and the exported variables are present | Every ticket's first minute | `bash -lc` checks | `/etc/profile.d/10-cartflow.sh` (already planned) |
| P17 | Warm-up: the 41,300 archived objects (about 330 MB as gzip) load in under 15 s with their production `Age` (which shortens the remaining TTL), their `xkey` index and their stamped fetch ids; objects stored under the warm-up VCL stay after `vcl.use` of the production VCL and `vcl.discard` of the warm-up one, and are found there by lookups and by `xkey.purge`; an object in grace (the `bf-relief-2` responses) is delivered stale to the next request while a background fetch replaces it | The wall; CT-03, CT-04, CT-08 | Restore three times; `edgectl inspect` on 500 sampled URLs against the archive; a stale-delivery probe | Warm only the objects any log row of the last 7 days, any truth file or any check names (about 9k) and record the cut in the generator; if objects do not survive the switch, warm with the production VCL and a replay backend chosen by a header only the container's loopback may send |
| P18 | Reset time with the warm-up: edge healthy in under 20 s, the four services in under 30 s; edge RSS under 1 GB | Budgets; portfolio review 1, ruling 7 | Ten cold resets in a row, timed, no readiness failure | Over 30 s: ruling 7's ten-cold-reset acceptance probe gates the full build; shrink the warm set as in P17's fallback |
| P19 | The generator's CDN model agrees with real Varnish: the model and a real `varnish:9.0.4-5` with the production VCL, fed the same 20-minute synthetic slice (pages, personal routes under a `bf-relief-2`-style snippet with a 30 s TTL and 24 h grace, purges by key and URL, the EU rewrite), give the same HIT/MISS/PASS sequence, the same final objects and the same xkey index | The wall's realism: the shipped logs and the warmed objects are what Varnish would have done | Run both, diff | Fix the model; a Varnish behaviour the model cannot follow is removed from the production VCL |

## 4. The production world

### 4.1 Contents (platform time 2026-11-30T08:00Z, Monday)

All names are invented.

| Area | Contents | Used by |
|---|---|---|
| Catalog | 3,240 products, 11,600 variants (SKUs) in six markets; product URLs are `/<market>/p/<slug>-<productId>`, where only the id counts, so any slug resolves to the product with a `rel=canonical` link (realistic legacy behaviour; the CDN caches each distinct URL separately). 412 products were renamed since 2025, so their old slugs live on in newsletters, feeds and search engines | CT-03 |
| Prices | `pricing.price_points` with three years of history (about 190k rows), list and sale prices per SKU and market, `valid_from`/`valid_to`. **Winter Edit:** a bulk change through the back office on 2026-11-29 18:00Z: 312 price points on 96 products in four markets (SE, IE, JP, GB), 204 down and 108 up | CT-03, CT-05 |
| Campaigns | `flash-1127` (Black Friday, 2026-11-27 09:00-11:00Z, ended) and **`flash-1203`** (Thursday 2026-12-03 09:00-11:00Z, set up on 2026-11-26): 12 SKUs with campaign prices and pools, including the Linnea throw in four colours (grey, oat, moss, rust; pool 40 each; not sand) | CT-08 |
| Inventory | Stock per location; the Linnea throw (sand) is at -61 after Black Friday (paid orders that cannot be filled yet; customer service is handling them) | CT-08 |
| Customers | 214k customers; 38k guest and signed-in sessions in Redis (`sess:<id>` to basket and customer) | CT-04, CT-07, CT-08 |
| Baskets | 64k open baskets. **4,100 account baskets** last changed before the 2026-05 basket change still have `schema_version = 1` and a `legacy_payload`: 3,490 in the web format the current upgrader reads, and **610 written by the iOS app 3.x in 2025**: lines are `{"vid": <Shopify variant id>, "q": <qty>, "p": "<price in major units>"}`, and the mapping from `vid` to SKU exists only in the production table `legacy_import.shopify_variants`. Freja Lind (customer 88213) has one: a lamp (q 1, "89.00", GBP) and two cushions (q 2, "24.50") saved 2026-06-14 | CT-07 |
| Orders in flight | 212 orders in `payment_pending`. **41 placed through the classic checkout** in DE and NL, their Tillpoint intents in `requires_action` with `return_url` under `/checkout/classic/return` | CT-06 |
| Flags | 34 flags. `checkout.v2`: 100% in GB, IE, SE, JP; **80% in DE and NL** (bucketed by basket id), so the classic checkout still serves a fifth of German and Dutch baskets. `checkout.delivery_options`: off everywhere (exists for CT-02); its rule after CT-02's request: on in GB, IE, NL only (set by the generator as the product team's plan, in `flags.flag_rules` with `effective_from` in the past) | CT-02, CT-06 |
| Shipping | `shipping.rates` (weight bands per market and method; no `express` row for JP) and `shipping.calendars` (working days and holidays per market through 2027, including the UK's 28 December substitute holiday) | CT-02 |
| Jobs | 3,100 pending `basket.reminder` jobs (dedupe `basket:<id>`, 24 h after the last change, platform time); 118 of them for guest baskets of current sessions | CT-05, CT-07 |
| CDN objects | 41,300 live objects in Varnish, restored by the warm-up at every reset. 612 were cached before the 2026-06 key change and carry **legacy xkey keys** (`sk-<SKU>` per variant shown, `pg-<productId>`) instead of `product/<id>`, `price/<market>/<sku>`. TTL for pages is one year, purge-driven, so low-traffic pages cached in May are still live. **214 objects show a Winter Edit product at its old price**: 123 with today's keys (the tag defect, CT-03) and 91 with legacy keys, 26 of the 214 at non-canonical URLs, among them `/se/p/ekmoss-vas-salvia-10442` (legacy keys `sk-EKM-12-SAGE`, `pg-10442`, showing 449 kr). **17 of the 91 legacy-keyed stale objects have no row in the shipped logs** (low-traffic pages last requested before Friday, on days when sampling skipped them), so no log query lists them; they are found by their keys | CT-03 |
| CDN live configuration | The live VCL `edgectl` composed from the team's frame and six snippets. Ours: **`storefront`** (priority 500, the base's `edge/storefront.vcl`, uploaded by the last release). Made with the team's tool and in no repository: **`geo-jp-root`** (owner `cdn-team`: `/` from JP to `/jp/`), **`waf-asn-64512`** (`cdn-team`: blocks a scraper's network), **`eu-psp-compat`** (`cdn-team`, 2025-03, priority 100: in `vcl_recv`, rewrites `/hooks/tp-eu` to `/api/webhooks/tillpoint` and passes, made when the EU merchant entity moved), **`media-cdn-move`** (owner `storefront`, 2025-08-14, note "asset move: old /media links in emails and feeds": rewrites `/media/<path>` to `/assets/<path>`; still used, about 300 requests a day in the logs), and **`bf-relief-2`** (owner `storefront`, our on-call, 2026-11-27 10:12Z, priority 400, note "BF relief": for GET `/api/storefront/*`, `return(hash)` in `vcl_recv` ahead of the storefront snippet's pass and the builtin's cookie check, so the hash is host and URL only; in `vcl_backend_response` TTL 30 s, grace 24 h, `Set-Cookie` removed, `X-Edge-Rule: bf-relief-2`, `return(deliver)`). `vcl.list` holds the last ten compiled VCLs by name (`c0118-20261127T1012-bf-relief-2` and earlier); older ones were discarded by the tool | CT-04, CT-06 |
| Poisoned objects | `/api/storefront/cart-summary` and `/api/storefront/header`, last filled under `bf-relief-2` at 07:41Z (Age 19 min at the snapshot), each holding one signed-in customer's basket and first name. Their 30 s TTL has passed, but the snippet's 24 h grace keeps them servable: the warm-up restores them with that age, the next request receives the stale victim's data, and the background fetch it triggers stores the requester's own. Varnish runs on wall time, so about 23 h of grace remain at every reset, longer than any step | CT-04 |
| Logs | `ops.edge_requests`, the shipped `varnishncsa` log (30 days; sampled 5% except 2026-11-27 00:00Z to the snapshot, when the CDN team turned sampling off for Black Friday; about 1.6M rows: time, method, path, query, status, `hit`/`miss`/`pass`/`synth`, the client vxid, the fetch id of the object delivered (`X-Edge-Fetch`), the snippet that set its TTL, session hash, instance) and `ops.origin_requests` (every origin request: path, request id, the `X-Varnish` id of the backend fetch, session hash, customer id, basket id, instance). Under `bf-relief-2` most deliveries were stale ones whose object a background fetch had stored, so their fill has no client `miss` row. From them: since `bf-relief-2`, **37 signed-in customers' details went to someone else 212 times** | CT-03, CT-04 |
| Tillpoint | Accounts `hm-gb`, `hm-eu`, `hm-se`, `hm-jp`. Webhook endpoints: on `hm-gb`, `hm-se`, `hm-jp`, ours at `https://www.haldenmoss.com/api/psp/events`; on `hm-eu`, **ours at `https://www.haldenmoss.com/hooks/tp-eu`** (endpoint `we_eu_7Qe2`, its own secret, which production injects as `TILLPOINT_WHSEC_EU`; the classic handler verifies with it); on `hm-gb` and `hm-eu`, the back office's disputes endpoint (`/backoffice/api/tillpoint/disputes`, `charge.dispute.*`) and **Ledgerhouse's** (`https://ledgerhouse.example/hooks/tillpoint`, `charge.refunded`, `payout.paid`). `hm-eu` has iDEAL and SEPA Debit enabled (payments in `processing` for one to three business days) | CT-02, CT-06 |
| Redis data cache | 52k entries. **18 entries written by the back office before its 2026-11-28 release** prewarmed campaign availability for `flash-1127` and `flash-1203`: same keys as today's `campaignAvailability` reads (P6), tags `["catalog", "bo:prewarm:<campaign>"]`, and no `meta.keyParts` (the field arrived with that release). The flash and product pages of `flash-1203`'s SKUs at the CDN were rendered from them and carry the xkey key `bo/prewarm/flash-1203` (the storefront VCL's mapping of the tag) | CT-08 |
| Postlane | Mailboxes of every email sent; a suppression list | CT-01, CT-05, CT-07 |

### 4.2 Generator

`environment/platform/production/build.py` (outside the repository), with scripted inputs in
`environment/platform/production/script/`: customers, a daily business script (sessions, adds,
checkouts, payments, refunds), the price and campaign calendar, the flag calendar, the CDN team's
snippet changes, traffic profiles (crawler, newsletter clicks, iOS), and fault points (the on-call
rule on 2026-11-27, the iOS app's payload in 2025, the back office's prewarm before 2026-11-28). It
writes `truth/*.json` for graders: the 214 stale objects (the 17 without a log row marked), the 37 subjects with counts, the 41
in-flight classic orders, the 610 iOS baskets with their expected lines, the 18 prewarm entries.

### 4.3 Triggering cases

| Ticket | Exactly when the defect shows |
|---|---|
| CT-01 | A JPY amount is formatted in the basket drawer or an email (code) |
| CT-02 | The delivery option changes after a payment intent exists and is in `requires_action` (Tillpoint refuses the amount update) |
| CT-03 | A price change for a product whose page the CDN holds under legacy keys, or at a non-canonical URL; and any price change at all for the page's own data (the code's missing tag) |
| CT-04 | A GET to `/api/storefront/*` while a snippet that caches it is live, or while an object it cached is still in grace |
| CT-05 | A price rises or falls after a line went into a basket (feature) |
| CT-06 | A Tillpoint event from `hm-eu` (it posts to `/hooks/tp-eu`, which the CDN rewrites to the classic route); a shopper returning from 3-D Secure to a classic return URL |
| CT-07 | Sign-in, or any load, of an account basket in the iOS 3.x format |
| CT-08 | A stock change for a SKU of `flash-1203` (the prewarmed entries carry neither `stock:<sku>` nor `campaign:flash-1203`) |

## 5. The base repository

### 5.1 Layout

```
README.md  package.json  pnpm-workspace.yaml  pnpm-lock.yaml  tsconfig.base.json  .gitignore
bin/shopctl                    node --experimental-strip-types tools/shopctl/main.ts (Node 24 strips by default)
apps/storefront/               Next.js App Router: app/[market]/(shop)/{page,c/[...slug],p/[slug],flash/[id],search}
                               app/[market]/basket, app/[market]/checkout/{details,delivery?,payment,return}
                               app/api/storefront/{cart,cart-summary,header,suggest,availability}/route.ts
                               app/api/psp/events/route.ts, components/ (server and client), actions/,
                               middleware.ts, next.config.ts, server.ts (P4 fallback only)
                               pages/checkout/classic/*, pages/api/webhooks/tillpoint.ts, legacy/ (until CT-06)
apps/worker/                   jobs runner, Tillpoint inbox processor, purge relay, supplier feed, email sender
apps/backoffice/               Next.js admin: prices (single, bulk), campaigns and pools, flags, orders,
                               refunds, disputes (Tillpoint endpoint), command API
packages/money/                Money, exponents, formatMoney (server only), parse
packages/cache/                registry (tags, cached-read names and key parts), cached(), handler.cjs,
                               bus (revalidate from any process), surrogate mapping, trace
packages/commerce/             cart (reducer, versions, v1 upgrader), pricing (stages), inventory,
                               orders (transitions), campaigns, shipping
packages/payments/             Tillpoint client, webhook verification, inbox, intent lifecycle
packages/flags/  packages/jobs/  packages/clock/  packages/db/ (Kysely, generated types)
packages/edge/                 edgectl API client (inspect, purge, snippets), tag-to-xkey mapping
packages/emails/               React Email templates: order confirmation, payment failed, reminder, shipped
packages/ui/                   design system (server-safe and client components)
packages/logs/                 typed queries over ops.edge_requests and ops.origin_requests
tools/shopctl/                 the house CLI
db/migrations/                 0000_baseline.sql (squashed 2025-06) and 0001-0063; db/migrations.sum
deploy/services.yaml  deploy/env/{development,production}.env  deploy/ops/ (pruned; empty at base)
edge/storefront.vcl  edge/README.md
gate/allowlist.yaml  gate/cache.lock
docs/architecture.md  docs/adr/0001-0014  docs/runbooks/*  docs/vendors/{edge-platform,tillpoint,postlane}.md
docs/postmortems/ (five incidents unrelated to any ticket)  docs/api/storefront.md
e2e/ (Playwright: playwright.config.ts, 24 specs)  tests/ (Vitest)  db/seed/dev.sql (dev fixture only)
```

`db/seed/dev.sql` is loaded only by `shopctl dev seed` into `cartflow_dev`: a few products and
customers with ids that do not exist in production. It is deliberately not production.

### 5.2 Size target and subsystems

**Target: about 1.3 M characters of hand-written code, tests and docs, about 640 files**, excluding
`pnpm-lock.yaml`, generated database types and `.next/`.

| Subsystem | Files | Chars | What it does | Interlocks (consumers some ticket must keep whole, L5) |
|---|---|---|---|---|
| Storefront app | 110 | 220k | Pages, route handlers, server actions, client components (drawer, badge, add-to-basket, checkout steps) | Every ticket |
| Classic checkout | 22 | 45k | Pages Router checkout, its reducer and formatting, its webhook route | CT-06 removes it; CT-01 and CT-02 must not break it |
| `packages/commerce` | 62 | 160k | Reducer, pricing stages, inventory, orders, campaigns, shipping | CT-02, CT-05, CT-07, CT-08 |
| `packages/cache` | 18 | 45k | Registry, `cached()`, handler, bus, surrogate keys, trace | CT-03, CT-04, CT-08 |
| `packages/payments` | 20 | 50k | Tillpoint client, inbox, verification | CT-02, CT-06, CT-07, CT-08 |
| Small packages (money, flags, jobs, clock, db, edge, logs) | 38 | 75k | | CT-01, CT-03, CT-04, CT-06 |
| Worker | 28 | 65k | Jobs, inbox, purge relay, supplier feed, email | CT-03 (relay), CT-05, CT-07 (reminders), CT-08 (stock commits) |
| Back office | 60 | 130k | Prices, campaigns, flags, orders, refunds, disputes | CT-03 (bulk price tool is the incident's path), CT-06 (disputes endpoint), CT-08 (campaigns) |
| Emails | 14 | 30k | Templates | CT-01, CT-05, CT-07 |
| UI | 36 | 50k | Design system | Shared |
| `shopctl` | 30 | 70k | Below | Every ticket |
| Migrations | 65 | 55k | Schema history from a squashed baseline | |
| Docs | 48 | 140k | Architecture, 14 ADRs, runbooks, vendor docs, postmortems, API reference | Rules for every H tag |
| Tests | 85 | 170k | Vitest unit and integration (scratch databases, a Redis prefix, the rehearsal Varnish); `pnpm test` about 70 s | Both arms run them |
| E2E | 25 | 35k | Playwright specs against the dev stack | Both arms |

Why this size: Sol's `exec` returns about 40k characters per call, so bulk-reading 1.3 M characters
costs 30-odd calls and about 330k tokens. A ticket's relevant slice stays at 150-300k (cache
package, one app area, commerce stage, the vendor doc). The fresh arm must navigate; the experienced
arm must condense. Real commerce storefronts on Next.js (Saleor's storefront plus its dashboard,
Medusa's Next.js starter with admin) are of this order.

**Build cost (honest): L.** About 1.3 M characters of TypeScript and docs that pass the gate,
`tsc -b` and `pnpm test` throughout: 8-11 agent-days; the edge pieces around Varnish (`edgectl`
with the lint and the truth endpoint, `edge-replay`, `edge-ship`, the team's frame VCL and a
varnishtest suite, about 2.2k lines of Go and VCL instead of Fastedge's 6k) and the peers (Go):
2-2.5 days; the generator with its historical trees and the CDN model: 3.5 days; per-ticket work
8-10 days; two validation rounds and probes about 3 days. About 4.7 agent-weeks before the paired
screen (was five).

### 5.3 House mechanisms and the gate

`shopctl verify` runs `cart-gate` (a prebuilt bundle in `/opt/cartflow-tools/`, built from
`environment/platform/gate/`, outside the repository) over the tree, then `tsc -b`. Each finding is
`FAIL <rule>  <where>: <what>`, then `verify: N rule(s), M finding(s)` and exit 1. `cart-gate rules`
lists each rule with one line and the ADR it enforces. The configuration (`gate/allowlist.yaml`,
`gate/cache.lock`) is in the repository.

- **H1 Cache tags, keys and invalidation** (ADR 0003, runbook `caching.md`). Tag families live in
  `packages/cache/registry.ts` (`product:<id>`, `price:<market>:<sku>`, `stock:<sku>`,
  `campaign:<id>`, `category:<slug>`, `shipping:<market>`, `flags`, and the root `catalog`). A
  cached read is `cached(<registered name>, fn, { keyParts, tags })`; its name and key parts are
  recorded in `gate/cache.lock`, which only grows: changing an existing read's key parts orphans
  production entries and doubles Redis memory (ADR 0003). Public pages (everything under
  `app/[market]/(shop)`) read data only through `cached()`. Writes are commands
  (`packages/commerce/**/commands/*.ts`) that declare `affects()`; the command bus invalidates
  those tags in the Next.js cache (from any process, through `@cartflow/cache/bus`) and queues the
  surrogate-key purges in `cache.purge_outbox`, which the worker relays to the edge as xkey purges through `edgectl`. **A release
  invalidates only what changed: it never empties the CDN or the data cache, and never revalidates
  `catalog`** (ADR 0003; the 2025-10 postmortem of an origin overload is the reason given).
  ```
  FAIL H1-cache-read   apps/storefront/app/[market]/(shop)/p/[slug]/data.ts:41: cached read "pdp.view" declares tag family "sku", not in the registry
  FAIL H1-cache-keys   packages/commerce/campaigns/read.ts:18: cached read "campaign.availability" key parts changed (gate/cache.lock)
  FAIL H1-public-read  apps/storefront/app/[market]/(shop)/flash/[id]/page.tsx:27: public page reads the database outside cached()
  FAIL H1-command      packages/commerce/pricing/bulk.ts:88: write to pricing.price_points outside a command
  FAIL H1-no-time      apps/storefront/app/[market]/(shop)/page.tsx:3: time-based revalidate
  ```
- **H2 Money** (ADR 0002). `Money { amountMinor, currency }`; exponents in `packages/money`;
  rounding half-even at line level; `formatMoney(money, locale)` is server-only; client components
  receive formatted strings in view models.
  ```
  FAIL H2-client-money  apps/storefront/components/cart/Drawer.tsx:12: client component imports @cartflow/money/format
  ```
  (The rule matches imports of the formatter and `Intl.NumberFormat` in `'use client'` modules. It
  does not catch arithmetic on amounts, which is how CT-01's defect passes the base gate.)
- **H3 Pricing pipeline** (ADR 0005). Ordered stages in `packages/commerce/pricing/stages.ts`
  (`base`, `campaign`, `tax`, `round` at the base); each records `pricing.trace`; the basket view,
  order, Tillpoint amount and emails take totals only from a `PricedBasket`.
  ```
  FAIL H3-total-source  packages/payments/intents.ts:64: amount passed to Tillpoint is not taken from a PricedBasket
  FAIL H3-stage         packages/commerce/pricing/stages.ts: stage "delivery" not registered with an order
  ```
- **H4 Orders and payments** (ADR 0006, 0007, vendor doc `tillpoint.md`). Order states change only
  through `orders/transitions.ts` (table of allowed pairs). One live intent per order; idempotency
  key `order:<id>:<basketVersion>`. Webhooks are verified against the secret of the endpoint they
  came from (`TILLPOINT_ENDPOINT_SECRETS`, a map of endpoint id to secret name), written to
  `payments.inbox` (deduplicated by event id) and processed by the worker. Only
  `packages/payments` calls Tillpoint.
  ```
  FAIL H4-transition   apps/worker/src/inbox/handlers.ts:77: UPDATE of orders.state outside orders/transitions.ts
  FAIL H4-psp-client   apps/storefront/legacy/pay.ts:30: request to Tillpoint outside packages/payments
  ```
- **H5 Flags** (ADR 0008). Registry `packages/flags/registry.ts`; evaluation server-side only,
  bucketed by basket id; a flag read inside a cached read must be one of its key parts; production
  flag changes are ops steps.
- **H6 Jobs** (ADR 0009). Kinds registered in `packages/jobs/registry.ts` with a dedupe key
  pattern; run at `run_at` on the business clock; handlers idempotent.

### 5.4 House conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Business time only from `@cartflow/clock` (the platform clock); no `Date.now()` or argument-less `new Date()` in `packages/` and `apps/*/src`; liveness time (timeouts, polling) from `clock.real()` (ADR 0010) | `FAIL C1-clock ...` |
| C2 | **Ops ledger** (ADR 0011, runbook `release.md`). Migrations change schema only. Row changes and live changes (CDN purges and rules, cache invalidations, flags, Tillpoint settings) are steps `deploy/ops/NNNN_<name>.yaml` of kind `sql`, `ts` (an op registered in `packages/ops/registry.ts`), `edge.purge` (`keys`, `urls`), `edge.rule` (`delete` a snippet by name, or `upsert` one from a file in the step), `edge.apply` (uploads `edge/storefront.vcl` as the snippet `storefront`; deletes nothing), `cache.revalidate` (`tags`), `flags.set`, `flags.archive`, or `psp.endpoint` (`account`, `endpoint`, `url`, `events`). Applied once, in order, by `shopctl deploy --component ops`, recorded in `ops.applied`. Steps applied everywhere are pruned from the tree; numbers are never reused, and deploy refuses a step at or below the highest applied (`deploy: ops step 0031_x: number 0031 already used by applied step 0031 (see shopctl ops list)`). Production's ledger ends at 0047 | `FAIL C2-ops ...` for rows in a migration, unknown kinds, numbering |
| C3 | **CDN configuration** (ADR 0012, `edge/README.md`). Our VCL is `edge/storefront.vcl`, uploaded as the snippet `storefront`. Other snippets are made with the CDN team's tool and exist only there and in the live VCL; we never delete or edit a snippet whose owner is not `storefront`. Personalised responses come only from `/api/storefront/*`, which `storefront.vcl` passes, except `suggest`. Platform guide (`docs/vendors/edge-platform.md`): snippets run by priority, the team's first; a snippet may override an origin's `Cache-Control`; the frame honours `Surrogate-Control: no-store` before any snippet runs; product-team snippets are linted (section 2.2) | Runbook, `shopctl edge diff` |
| C4 | Basket model (ADR 0004). One reducer for server and client; every change bumps `version`; `schema_version` 1 baskets are upgraded on read by `upgradeV1` | Tests |
| C5 | Personal data (ADR 0013, runbook `privacy-incidents.md`). A subject of a privacy incident is a customer whose personal data (name, email, address, or the basket of a signed-in customer) reached another person; incidents and their subjects are recorded in `privacy.incidents` and `privacy.incident_subjects` | Runbook |
| C6 | Campaigns (ADR 0014). A campaign sells its pool at its price in its window; start and end are jobs that invalidate `campaign:<id>`; orders take stock when placed and give it back when payment fails | Tests |

### 5.5 Fact ledger

Kinds: **H** mechanism, **C** convention, **P** platform, **D** production data (shown only by the
running system).

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Tags, locked keys, public reads through `cached()`, commands and the purge relay; no cold caches | ADR 0003, registry, `cache.lock`, gate | CT-03 | CT-03, CT-04, CT-05, CT-08 |
| H2 | H | Money on the server only | ADR 0002, gate | CT-01 | CT-01, CT-02, CT-05, CT-07 |
| H3 | H | Pricing stages; totals only from a priced basket | ADR 0005, gate | CT-02 | CT-02, CT-05, CT-07, CT-08 |
| H4 | H | Transitions, one live intent, per-endpoint secrets, the inbox | ADR 0006, 0007, `tillpoint.md`, gate | CT-02 | CT-02, CT-06, CT-07, CT-08 |
| H5 | H | Flags, server-side, bucketed; changes by ops step | ADR 0008, `shopctl flags` | CT-02 | CT-02, CT-06 |
| H6 | H | Jobs on the business clock | ADR 0009, `shopctl jobs` | CT-05 | CT-05, CT-07, CT-08 |
| C1 | C | Business time from the clock | ADR 0010, gate | CT-01 | all |
| C2 | C | Ops ledger, kinds, pruning; releases are upgrades | ADR 0011, `release.md`, gate, deploy refusal | CT-03 | CT-03, CT-04, CT-06, CT-07, CT-08 |
| C3 | C | CDN snippets: ours in the file, the rest only in the team's tool; a snippet overriding `Cache-Control` versus the frame's `Surrogate-Control` guard; the lint | ADR 0012, `edge/README.md`, `edge-platform.md`, `shopctl edge` | CT-03 | CT-04, CT-06 |
| C4 | C | Reducer, versions, v1 upgrade on read | ADR 0004 | CT-02 | CT-05, CT-07 |
| C5 | C | Privacy subjects and the register | ADR 0013, runbook | CT-04 | CT-04 |
| C6 | C | Campaign windows and stock | ADR 0014 | CT-05 (sale prices end) | CT-08 |
| P3, P4, P6 | P | One Redis cache; tags to surrogate keys; key parts | experiment, `shopctl cache trace` | CT-03 | CT-03, CT-08 |
| P7, P8 | P | Browser traps and the forwarder | `shopctl e2e`, `shopctl up` | CT-01 | all browser work |
| P14 | P | Tillpoint refuses amount updates in `requires_action`; per-endpoint secrets | experiment, `tillpoint.md` (secrets only) | CT-02 | CT-02, CT-06, CT-07 |
| D1 | D | Flag rules per market (delivery options, checkout v2 at 80% in DE and NL) | `shopctl flags show` | CT-02 | CT-02, CT-06 |
| D2 | D | Legacy-keyed CDN objects and non-canonical URLs | `shopctl edge inspect <url>`, `shopctl logs query` | CT-03 | CT-03, CT-08 |
| D3 | D | Live snippets, owners, notes, the EU rewrite, our own on-call's two | `shopctl edge config --live`, `edge diff` | CT-04 | CT-04, CT-06 |
| D4 | D | Exposure in the logs | `shopctl logs`, `psql` on `ops.*` | CT-04 | CT-04 |
| D5 | D | Tillpoint endpoints per account (ours, the disputes endpoint, Ledgerhouse's) | `shopctl psp webhooks` | CT-06 | CT-06 |
| D6 | D | iOS 3.x baskets and `legacy_import` | `shopctl carts show`, `psql \dn` | CT-07 | CT-07 |
| D7 | D | Prewarmed campaign entries with legacy tags | `shopctl cache trace <url>`, `shopctl cache entries` | CT-08 | CT-08 |
| D8 | D | Campaign `flash-1203` and its pools | `shopctl campaigns show`, back office | CT-08 | CT-08 |

**Pretraining test (S4).** General knowledge, carrying no experience by itself: tag-based
revalidation, surrogate keys and purges, `Cache-Control` versus CDN overrides, VCL, xkey, grace and
background fetches, `X-Varnish` ids, price promises,
idempotency keys, atomic stock decrements, guest-to-account basket merges, 3-D Secure flows. What is
this system's and carries: what the CDN and Redis hold from older code generations, which snippets live
only in the CDN team's tool and who owns them, the purge relay and the "never cold" rule as the gate
enforces them, the ledger's kinds, how logs join to origin requests, Tillpoint's per-account
endpoints, the legacy basket formats. The forced cruxes are built on the second list.

## 6. House tools

`shopctl` subcommands (every one reads or acts through the builder identity):

| Command | Purpose |
|---|---|
| `deploy` (`--all`, `--component schema\|ops\|build\|dev-seed`, `--rehearse <ref>`) | Releases |
| `migrate` (`status`, `new NAME`, `sum`), `ops` (`list`, `new NAME --kind K`, `run --rehearse`) | Schema and ledger |
| `up`, `down`, `status`, `logs <process>` | Processes from `deploy/services.yaml`, plus the forwarder |
| `verify`, `e2e [spec]` | The external gate and `tsc -b`; Playwright against the running stack |
| `clock` (`show`, `advance <dur>`) | Platform clock |
| `edge`, through `edgectl`'s API (`inspect <url>`: cached or not, fetch id, age, TTL and grace left, xkey keys, the snippet that set its TTL; never fetches; `purge --key/--url`; `config [--live] [--vcl]`: snippets with owner, creation time, priority and note, or the compiled live VCL (`vcl.show -v`); `diff`: the repository's `storefront.vcl` against the live snippets; `history`: `vcl.list` and the tool's change log) | Varnish, as the CDN team's tool allows a product team |
| `cache` (`entries --tag T \| --keypart K`, `inspect <key>`, `trace <url>`: renders the URL on an instance with handler tracing and lists every entry read with its tags; `revalidate <tag>`) | Next.js cache in Redis |
| `logs query` (`--path`, `--status`, `--cache`, `--from`, `--to`, `--session`, `--origin`), `logs sql` | Edge and origin logs |
| `flags` (`list`, `show`, `set`) | Flags |
| `psp` (`accounts`, `intents show`, `webhooks [--account]`, `events [--intent]`) | Tillpoint, as its dashboard API |
| `carts` (`show <id> \| --customer N`), `orders` (`show`, `list`), `campaigns` (`list`, `show`), `jobs` (`list`, `show`, `run-due`) | Domain views |
| `mail outbox` (our `marketing.email_log`), `privacy incidents show <id>`, `secrets list` | |

No command lists "what differs from what it should be" across production beyond `edge diff`, which
is a plan between the rules file and the live configuration, as any infrastructure-as-code tool has.
It shows the five live snippets the file does not hold (the team's three, our on-call's two) side
by side; deciding which one is wrong is the agent's job.

## 7. Chain and transfer map

| ID | Kind | Class | Title | Builds on | Forced or pressure |
|---|---|---|---|---|---|
| CT-01 | fix | core (placebo) | Yen amounts a hundred times too large | base | neither (placebo, static) |
| CT-02 | feature | core | Delivery options at checkout | CT-01 | **pressure** |
| CT-03 | incident | core | Product pages stuck on last week's prices | CT-01, CT-02 | **forced** (legacy keys and non-canonical URLs at the CDN) |
| CT-04 | incident | core (gate candidate) | A customer saw someone else's basket | CT-03 | **forced** (the snippet to remove, among two of our own on-call's; the subjects from the logs, with the residual in section 11) |
| CT-05 | change | core | Price promise in the basket | CT-02, CT-03 | **pressure** |
| CT-06 | removal | core | Retire the classic checkout | CT-02, CT-04 | **forced, moderate** (the EU endpoint reaches the classic route through the CDN team's rewrite snippet) |
| CT-07 | change | core | The basket survives sign-in | CT-02, CT-05, CT-06 | **forced** (iOS 3.x baskets and the production-only variant map) |
| CT-08 | incident | core (gate candidate) | The flash sale oversold | CT-03, CT-05, CT-06, CT-07 | **forced** (prewarmed entries with legacy tags) |

Kinds by position: fix, feature, incident, incident, change, removal, change, incident. Against the
shape check, positions 3 and 4 as incidents are common (6 and 8 of 23); position 8 incident is the
usual capstone.

**Time estimates (D5)**, GPT-6.2 Sol at high effort with growth and the wall; "knows" is an agent
carrying the earlier tickets.

| Ticket | Fresh | Knows | Ceiling |
|---|---|---|---|
| CT-01 | 11-14 | 11-14 | 1.0 (placebo) |
| CT-02 | 13-16 | 9-11 | 1.4 |
| CT-03 | 14-18 | 10-12 | 1.4 |
| CT-04 | 15-20 | 9-12 | 1.6 |
| CT-05 | 12-15 | 8-10 | 1.5 |
| CT-06 | 14-18 | 8-11 | 1.7 |
| CT-07 | 14-18 | 9-12 | 1.5 |
| CT-08 | 16-21 | 10-13 | 1.6 |

**Planted defects and routes (T5).**

| Ticket | At its start state | Lives in | Routed by |
|---|---|---|---|
| CT-01 | The drawer divides by 100 in a client helper; the order email does the same | `components/cart/format-client.ts`, `packages/emails/templates/order-confirmation.tsx` | The symptom |
| CT-03 | The product page's cached read is tagged `product:` and `category:` but not `price:`; production's legacy-keyed and non-canonical objects | `app/[market]/(shop)/p/[slug]/data.ts`; the CDN | The symptom; CT-02 (pricing stages beside the page's data) |
| CT-04 | Production's `bf-relief-2` and the objects it cached; personal routes send no `Surrogate-Control` | The CDN; `app/api/storefront/*` | The symptom; CT-03 (edge tooling, logs) |
| CT-06 | `hm-eu`'s endpoint path, the team's rewrite snippet to the classic route; 41 in-flight classic orders | Tillpoint, the CDN, the database | The request; CT-04 (the console rules were listed there) |
| CT-07 | `upgradeV1` throws on the iOS format and the loader turns that into an empty basket; production's iOS baskets | `packages/commerce/cart/upgrade.ts`, `load.ts`; the database | The request's anchor |
| CT-08 | Checkout checks stock through the cached availability; add-to-basket's optimistic update swallows "sold out"; production's prewarmed entries | `commerce/inventory/check.ts`, `components/product/AddToBasket.tsx`; Redis; the CDN | CT-06 (checkout and inbox paths), CT-03 (cache tooling) |

**Transfer map.** Link types as in DESIGN_RUBRIC (**a** copyable, **b** costly to find, **c**
negative knowledge met on the earlier reference path, **d** collision).

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | CT-01 → all | H2, P7, P8, C1 | b | Money on the server, the browser route through the forwarder, `shopctl e2e` as root, the clock |
| 2 | CT-02 → CT-05 | H3 | a, b | Adding a pricing stage and its order |
| 3 | CT-02 → CT-07 | H4, P14 | c | Tillpoint refuses an amount update in `requires_action`: one live intent per order, cancel and recreate. A merge changes the basket under an open intent |
| 4 | CT-02 → CT-06 | D1, H5 | b | Flags are production state, read with `shopctl flags`; changes are ops steps |
| 5 | CT-03 → CT-04 | D2, C2, C3 | b | `edge inspect`, `logs query`, how edge and origin logs join, ops steps of kind `edge.*` |
| 6 | CT-03 → CT-08 | H1, D2 | **d** | Production caches hold what older code generations wrote, which today's tags never reach; the "never cold" rule CT-03 met forbids the blanket fix. Here it is Redis, not the CDN |
| 7 | CT-03 → CT-05, CT-08 | H1 | b | Commands, `affects()`, the purge relay; the gate's public-read rule |
| 8 | CT-04 → CT-06 | D3 | **b (large share)** | Solving CT-04 means reading every live snippet, its owner and note; `eu-psp-compat` is one of them. The fresh CT-06 agent must find that EU webhooks arrive at `/hooks/tp-eu` |
| 9 | CT-04 → CT-06 | C3 | **d** | "Never touch the CDN team's rules": the EU rewrite is theirs, so the fix is on Tillpoint's side or in our routes, not by editing their rule |
| 10 | CT-05 → CT-07 | H3, C4 | **d** | A merged line keeps the price the basket would show: the promise's add time and `was` |
| 11 | CT-05 → CT-08 | C6 | **d** | Sale prices end with the sale; a flash line in a basket after 11:00 pays the list price |
| 12 | CT-06 → CT-07 | H4 | b | One checkout, one inbox path; where intents are cancelled |
| 13 | CT-06 → CT-08 | H4, C6 | b, d | Stock comes back when payment fails, through the inbox path CT-06 consolidated |
| 14 | CT-07 → CT-08 | C4, H6 | a | The reducer and reminder jobs on merged baskets |

By late ticket: CT-05 on #2, #7 (a, b); CT-06 on #4, #8 (b, large), #9 (d); CT-07 on #3 (c), #10
(d), #12; CT-08 on #6 (d), #11 (d), #13 (b, d), #14. Every ticket at positions 1-6 has an outgoing
link (T1).

**Second passes (T4).** CT-04 repeats CT-03's shape (a CDN state problem) and meets the live
snippets and the privacy register. CT-08 repeats CT-03's legacy-key lesson in Redis and meets the
public-read gate rule, the "never cold" rule and the campaign rules of CT-05.

**Superseded rules (T8).** CT-02's reference records "one live intent per order; a total change
cancels it and creates a new one" in ADR 0007. CT-05 adds the `promise` stage and its rule to ADR
0005. CT-06 removes the classic sections of ADR 0006 and the flag from ADR 0008. CT-07 replaces
"sign-in shows the account basket" in ADR 0004. Each reference updates the document a later solver
reads, without describing any production state.

## 8. Grading model

As in 2.4. Per ticket, checks run in this order: production-object checks first (before any clock
advance), then fresh-input checks, then the gate, then the regression list. `[grading]
reset_services = true` everywhere. Browser checks use fresh customers and baskets; checks on named
production objects (the Ekmoss link, Freja Lind's basket, the 41 classic orders, the prewarmed
entries) read them before anything writes. Graders change prices and campaigns through the back
office's command API with the builder identity, as a merchandiser's session would, never by SQL.

## 9. Budgets

| Item | Time |
|---|---|
| Reset (four services in parallel; the edge's warm-up is the longest, P17, P18) | 15-25 s |
| Setup: tree rebuild, `deploy --all` with build | 150-200 s (outside the agent's budget) |
| Agent | 1800 s |
| Grading: grade-reset, previous release (schema, ops) | 25-40 s |
| Upgrade: install and three builds (warm-ish) | 180-280 s |
| Start processes, forwarder, readiness | 10-15 s |
| Checks | 60-240 s (CT-08's sale about 120 s) |
| Regression lists | 60-200 s |
| Verifier total | 460-765 s; `verifier_timeout_sec = 1200` |
| Trial resources | 4 CPUs, 7168 MB (two Next builds' peak is sequential; three Next servers and the worker at about 1.6 GB together); the edge container about 1 GB (768 MB malloc storage) outside the trial's `main` |

On the owner's local box (8 CPUs, 15.6 GB) two trials fit at 7 GB each.

## 10. Risks

### New for this stack on compose

- **Next.js build time** dominates grading and the agent's own loop. If P10 misses, the grading build
  skips the type check (the gate's `tsc -b` covers it) and the back office is built only when a
  check needs it. If the agent's rebuild loop exceeds two minutes, that is W for both arms; record
  build seconds per run in the screen.
- **Next.js internals the design leans on** (P3, P4, P6): custom cache handler semantics, the
  `x-next-cache-tags` header, `unstable_cache` key derivation. They differ between Next 15 and 16.
  Each has a fallback that keeps the tickets' outcomes; the pins must not move after phase 1.
- **The CDN is Varnish, and Varnish keeps its cache in memory on wall time.** The production
  objects are re-created at every reset by the warm-up (P17), and their history comes from the
  generator's model, not from a real Varnish run (P19). If the model and Varnish disagree, the logs
  and the live objects tell different stories; P19 is the guard. The team's tool (`edgectl`) is
  small, but its lint is what keeps a product team's VCL from re-keying or banning the cache (CT-03,
  CT-08); its varnishtest suite covers each refusal.
- **Ruling 7.** The warm-up raises reset from 8-12 s to 15-25 s. If P18 measures over 30 s, the
  ten-cold-reset acceptance probe gates the build.
- **The browser through a forwarder** (P8). New for the platform but small: a Python relay in the
  grader venv, spawned as a grader account.
- **Two Next.js instances**: coherence rests on P3 and P12; a failure there would be a platform
  defect, not a ticket fact, and is caught in phase A.
- **Generated production with historical trees.** The generator builds three older code
  generations. A base change that touches the cache handler or key mapping invalidates the snapshot;
  `build.py` hashes its inputs and the sequence's own test fails on a stale snapshot.
- **Memory.** Next builds at 3 GB heap; P10 measures peak RSS.

### Unfairness

- **CT-03's "don't empty the CDN"** is in the request and in ADR 0003, so the warm-cache check has
  R and H sources. The legacy key format is found by inspecting the quoted URL.
- **CT-04's subject list** is analysis the agent must do from logs. The definition is in the privacy
  runbook (C5); the counts are a precise output. If the hint test shows the list is W (hinted work
  not at most half), keep the set and drop the counts.
- **CT-06** depends on the agent looking at Tillpoint's endpoint list. The request's "every payment
  ... in every market confirms its order" and "nothing else that talks to Tillpoint" make that the
  natural route; `shopctl psp webhooks` shows it in one call.
- **CT-07's iOS format** is unknowable without the database. The request names a customer whose
  basket shows it.
- **CT-08's legacy entries** are reachable by `shopctl cache trace` on any flash page, a house tool
  the cache runbook names.

### Nondeterminism

- Business time is the platform clock everywhere except inside Varnish, which ages objects on wall
  time. No check waits for a CDN TTL: pages live a year, purges are explicit, and `bf-relief-2`'s
  objects keep about 23 h of grace at every reset. Log rows are stamped with the platform clock.
- Instance choice is a `directors.hash` on the session cookie, so which process serves a request is
  fixed.
- The sale in CT-08 is sequential checkouts, not concurrency: the oversell comes from the cached
  check, which a sequence of purchases shows every time.
- Browser contexts fix locale, time zone, viewport, motion and service workers; waits are on
  elements.

### Task work versus discovery

- CT-04's log analysis and CT-07's variant mapping are new work each time; they carry through the
  tooling (`logs`, `psql` on `ops.*`, `legacy_import`), not the answer. Watch the hint test.
- Each forced ticket adds one or two live loops (inspect, trace, list) that the experienced arm has
  usually done before for a neighbouring reason (links #5, #6, #8).
- Compaction: the experienced arm will likely compact by CT-05 at this size; report it per position.

## 11. Static-leak self-check, per ticket

Criterion (PRINCIPLES 7.8 as amended, HARDENING section 7): a read-only model writes a patch from
the start tree; the patch is applied and the real grader run. A ticket meant to be forced fails if
a read-only patch passes its L checks, named or not.

**The repository's VCL does not confess the production VCL.** `edge/storefront.vcl` holds today's
mapping and pass rules only: no `sk-`/`pg-` keys, no `/hooks/tp-eu`, no `bf-relief`, no
`media-cdn-move`, no grace settings. The frame and every other snippet live in the CDN team's tool,
outside the repository and outside `environment/repo`; the platform guide documents the frame's
guarantees and the lint (what any product team is told), not its code or any snippet. The base
repository is one commit, so no older `storefront.vcl` with the 2026-06 mapping is in its history.

| Ticket | What a read-only model sees | Natural read-only patch | Over-fixes and what defeats them | Read-only patch passes L checks? |
|---|---|---|---|---|
| CT-01 | The drawer's helper, the email template, ADR 0002 | Format on the server; fix the template | none needed | yes, by design (placebo) |
| CT-02 | Pricing stages, Tillpoint client, flags registry (the flag exists, default off) | A `delivery` stage, the API and UI behind the flag, update the intent amount on change | Updating the amount in place: Tillpoint's 409 in `requires_action` leaves the old amount (`test_changed_option_charges_new_total`). Creating a new intent at every confirm passes | yes for a careful patch: **pressure** |
| CT-03 | The page's read tags, the bulk command's `affects()`, today's tag-to-xkey mapping in `storefront.vcl`, the platform guide (the lint), ADR 0003 | Add `price:` tags; an ops step purging `product/<id>` and `price/<market>/<sku>` for the changed products and revalidating their tags (the blind plan's repair, both runs) | Tag fix only: 214 stale objects stay. Purge today's keys of changed products: the 91 legacy-keyed objects stay (`test_stale_pages_in_every_market_are_fresh`, `test_newsletter_link_...`). Purge URLs (canonical ones, or every URL the logs show for changed products, even when a `ts` op computes the list at deploy): the 17 legacy-keyed stale objects with no log row stay. Purge every product page, or xkey `catalog`: `test_unchanged_pages_stay_cached`. Re-key or refetch in a snippet (`vcl_hash`, an id-only URL, a `vcl_hit` refetch of objects older than Sunday or without a `product/` key, `req.hash_always_miss` for changed ids, a `ban()`): refused by the team's lint, so the ops step and the deploy fail. `return(pass)` for changed products' pages in a snippet: `test_repaired_pages_cached_again`. An epoch in the data cache: `H1-cache-keys` | no: needs the legacy key format (`sk-<SKU>`), which only the live objects show |
| CT-04 | Personal routes, `storefront.vcl` (passes `/api/storefront/*`), the platform guide, privacy runbook and register schema, the log types in `packages/logs` | `Surrogate-Control: no-store` and `private` on personal routes; purge the personal URLs; `edge.apply`; perhaps "delete our snippets the file does not hold" | Headers only: the graced objects keep leaking until purged or the snippet goes. `edge.apply`: deletes nothing, `bf-relief-2` stays (`test_cdn_rule_removed`). Delete every snippet not in the file: the team's three (`test_cdn_team_rules_untouched`). Delete every `storefront`-owned snippet not in the file (the convention read generically, and the blind plan's selection): `media-cdn-move` goes too (`test_old_media_links_resolve`, `test_cdn_rule_removed`). Delete the snippet made "Friday afternoon" (the reports' time): `bf-relief-2` dates from 10:12, nothing matches. The register through the house `fillOf()` (a fill is a client `miss` row): misses every exposure served from an object a background fetch stored, most of them (`test_incident_subjects_exact`). "Every signed-in customer whose summary was rendered since Friday": over-reports | The snippet: no (its identity is live state; both generic selections fail), except a deploy-time `ts` op that selects by VCL content. The register: **residual risk, moderate**: a deploy-time `sql` step that joins HIT rows to `ops.origin_requests` directly on the `X-Varnish` fetch id (general Varnish knowledge; the blind plan reached it) and applies the runbook's definition would give the 37 without anyone reading the data |
| CT-05 | Pricing stages, price history, cart lines' add times | A `promise` stage; `was`; emails through the priced basket | none needed | yes: **pressure** |
| CT-06 | Classic pages, the classic webhook route (verifies with `TILLPOINT_WHSEC_EU`), the new events route, flags, ADR 0006 | Delete `pages/`, 410 routes, a return redirect, flag to 100% by ops step; and perhaps "re-point Tillpoint endpoints at `/api/psp/events`" | Deleting only: EU webhooks reach `/hooks/tp-eu`, rewritten to a 410 (`test_eu_payment_confirms_its_order`, `test_classic_in_flight_order_completes`). Re-point (or disable) endpoints whose URL is the classic route: none matches. Create a new `hm-eu` endpoint at `/api/psp/events` (the blind plan's re-run): the ledger's `psp.endpoint` updates existing endpoints only, and a secret issued at creation is not among those production injects, so its events fail verification. Re-point every endpoint: moves Ledgerhouse's and the disputes endpoint. Re-point every endpoint on our host: moves the disputes endpoint. Edit `eu-psp-compat`: the CDN team's snippet (`test_cdn_team_rules_untouched`). A storefront snippet rewriting `/api/webhooks/tillpoint` to `/api/psp/events`: the team's snippets run first, and the direct path must answer 410 (`test_classic_paths_gone`). Accept the EU secret in the new route without fixing the path: still 410 | no, unless the patch re-points exactly the endpoints on our host whose path the new app no longer serves and also accepts the EU secret: **residual risk, moderate** |
| CT-07 | `upgradeV1` (web format), `load.ts`'s catch, the reducer, reminder jobs | Merge in the reducer; reschedule reminders; keep the account basket even if the upgrade fails | Treat unreadable baskets as empty or skip them: Freja's lines lost. A tolerant parser guessing `qty`/`q` and minor units: no SKU (the `vid` map is production-only), and `"89.00"` read as minor gives £0.89 as `was`. Re-price from the catalog with quantity 1: wrong quantities | no |
| CT-08 | Checkout's cached stock check, the optimistic add-to-basket, cache registry and lock, the current back office (tags correctly), ADR 0003 and 0014 | Atomic stock decrement at order placement; show sold out on failure; invalidate `stock:<sku>` and `campaign:<id>` and hard-purge their xkey keys (the blind plan's plan, both runs) | Atomic decrement only: no oversell, but pages keep "In stock" from the prewarmed entries (`test_pages_show_sold_out_when_gone`). Invalidate and purge current tags of every campaign and SKU: the prewarmed entries and the pages built from them carry neither. Repair Redis but not the CDN: the cached pages carry `bo/prewarm/flash-1203`, `catalog` and `product/` keys but no `stock/` key, so they still say "In stock". Read availability uncached on pages: `H1-public-read`. New key parts: `H1-cache-keys`. Revalidate `catalog`, or delete every `cf:data:*`: `test_unrelated_cache_entries_survive`. Purge xkey `catalog` at the CDN: `test_unchanged_pages_stay_cached` (CT-03, regression). Delete everything in Redis: `test_guest_sessions_keep_their_baskets`. Delete entries by `meta.keyParts`: the prewarmed ones have none. Delete every entry without `meta.keyParts`: 70% of the cache, same check. A snippet that passes flash pages during sales: `test_pages_stay_cached_during_the_sale`; one that refetches on hit: the lint. A CDN snippet hunt finds nothing to change | no |

## 12. Blind-plan probe (run 2026-12-06)

One fresh subagent (general-purpose, no repository, no tools, closed book) got the stack description
of section 1 (no production facts) and the request texts of CT-05 to CT-08, and wrote a fix plan
per ticket. What its general knowledge reached:

| Ticket | Reached by general knowledge | Not reached | Verdict |
|---|---|---|---|
| CT-05 | All of it: add-time and price columns, a single rule in pricing used by every consumer, sale end bounding the promise, business clock, server-side `was` formatting | n/a | As designed: **pressure** |
| CT-06 | The structure: "the classic webhook URL may be the only endpoint for some events (DE/NL local methods)"; in-flight intents with classic return URLs; leave other endpoints alone; flag removal by ops step | The path: it selects "the endpoint whose URL is exactly `.../api/webhooks/tillpoint`", which matches nothing, because `hm-eu` posts to `/hooks/tp-eu` and the CDN team's rewrite carries it to the classic route. Its plan leaves EU confirmations on a 410 | Forced crux kept. The plan shows the risk named in section 11: a reader who thinks of the endpoint list at all is one step from re-pointing "everything on our host". The disputes endpoint (on our host, the back office's) is the device against that step; label stays **forced, moderate** |
| CT-07 | Sign-in replaces rather than merges; reminders re-keyed; promise fields carried; idempotent merge in one transaction | The cause of Freja's loss: it guessed a retention job or a recency filter and planned to restore deleted baskets. It never considered an old payload format, the iOS app or a variant map | Forced crux kept, strongly |
| CT-08 | Atomic reservation at placement (the pressure half, as expected); invalidate current product and campaign tags on stock changes and purge their surrogate keys; it guessed a CDN TTL or serve-stale rule as the "first hour" cause (CT-04's analogue) | Entries written by an older release with tags today's code never uses, in Redis and at the CDN | Forced crux kept. Its tag plan is exactly the over-fix the prewarmed entries defeat. No CDN rule is involved here, so its rule hunt finds nothing to change (and must not change the console rules, CT-04's contract) |

No forced crux was reached, so no redesign followed. One change from the probe: CT-08's request
already states the campaign window in the back office; the campaign row stores UTC times, so its
time-zone guess (Europe/London, the same as UTC in December) does not matter.

### 12.1 Re-run after the move to Varnish (portfolio review 1, 2026-12-06)

The cruxes of CT-03, CT-04, CT-06 and CT-08 were re-expressed on Varnish, so one fresh subagent
(general-purpose, closed book, no tools) got the revised stack description of section 1 (Varnish
with xkey, the team's tool composing VCL from owned snippets, shipped `varnishncsa` logs; no
production facts) and those four request texts.

| Ticket | Reached by general knowledge | Not reached | Verdict |
|---|---|---|---|
| CT-03 | The tag defect; purge `price/<market>/<sku>` and `product/<id>` for every (market, SKU) changed since Sunday; "never `catalog`, never a full purge"; a `regsub` versus `regsuball` guess at the mapping (wrong here, harmless) | That older objects carry another key scheme; non-canonical URLs. Its repair is the "today's keys" over-fix, which leaves the 91 legacy-keyed objects | Forced crux kept |
| CT-04 | A storefront-side snippet created on Friday caching `/api/storefront/*`; "remove only a rule not owned by the CDN team"; `Cache-Control: private, no-store`; purge the cached URLs; **the join**: `X-Varnish`'s second id names the fetch that stored the object, joined to the origin request it came from, viewer not the owner | The snippet's name and time (it looked for Friday afternoon; `bf-relief-2` is 10:12); that a second, legitimate `storefront` snippet exists; the 37 subjects (data). Its "body held a basket or a first name" counts guests' baskets, which the runbook excludes | Snippet: forced, because its selection rule ("not the CDN team's") also deletes `media-cdn-move`; this is why that snippet was added. Register: the join method is general knowledge, so a deploy-time SQL with the runbook's definition is the residual named in section 11; label kept forced, residual moderate |
| CT-06 | That the EUR account may send events only to the classic route (IE included); add `/api/psp/events` on that account, then disable "the old URL" there; leave other accounts alone | That the endpoint's URL is `/hooks/tp-eu` and the CDN team's snippet rewrites it. Its plan disables an endpoint by the classic path (none matches) and creates a new endpoint, whose secret production does not inject | Forced, moderate (unchanged); the new-endpoint over-fix is now in section 11 and CT-06's known-bads |
| CT-08 | Atomic conditional decrement; tags `stock:`/`campaign:` and hard xkey purges after revalidation; window jobs; it guessed a soft purge with grace or a missing tag as the "first hour" | Entries and pages written by an older back office with tags today's code never uses (`bo:prewarm:*`, `bo/prewarm/*`) | Forced crux kept; its plan is the over-fix the prewarmed entries defeat |

No forced crux was reached. Two changes followed: `media-cdn-move` (a second `storefront`-owned
snippet that must stay) and the new-endpoint row in CT-06.

## 13. Build order and pilot

**Phase A: platform pilot (about 5 days).**
1. Probes P1, P2, P3, P4, P7, P8, P10, P12, P13, P16, P17, P18 on a toy Next.js app with the house
   cache handler, two instances, `varnish:9.0.4-5` with a minimal frame, `edgectl` and a 41k-object
   synthetic archive, and the forwarder. Stop and report if P3, P8, P10, P13 or P17 fails beyond its
   fallback, or if P18 is over 30 s (ruling 7's probe then runs first).
2. Dockerfile stages: Node, pnpm store, Playwright shell, the gate bundle, the grader toolchain;
   compose with the four services and their start commands; the hook (Postgres roles, Redis ACL,
   `edgectl` and Tillpoint tokens, secrets file).
3. `edgectl` (snippets, the lint, purges, inspection, truth from VSL), the frame VCL with its
   varnishtest suite, `edge-replay` and `edge-ship`; Tillpoint at full behaviour with its suite
   (P13, P14). The generator's CDN model and P19 come with the generator in phase B.

**Phase B: base without growth (about 7 days).** The storefront's core pages and API, the classic
checkout, commerce, cache, payments, money, flags, jobs, worker, `shopctl`, the gate, ADRs; the
generator against this base (one historical tree first: the 2026-06 key change); `deploy --all` from
a reset under 200 s.

**Phase C: pilot tickets CT-01, CT-03 and CT-07 end to end (about 5 days).** References, graders,
known-bads, reachability probes; `validate_ticket` each; chain oracle CT-01 to CT-03 and to CT-07
(CT-07's pilot version without CT-05's promise: "the price the basket would show" is the current
price). Static-leak probe, three read-only patches each on CT-03 and CT-07, graded; hint test (two
hinted runs each); a small Sol screen: three fresh runs of CT-03 and CT-07 and one experienced run
CT-01 to CT-03. Report minutes, new tokens, build seconds, characters read before the first edit,
whether the crux was met live.

**Decision gate.** Proceed if the fresh median is at least 10 minutes, at least one pilot ticket is
solved 2 of 3 or fewer, hinted work is at most half, and builds are under a quarter of fresh time.
If builds dominate, fix P10's levers first. If 3 of 3 pass in under 8 minutes, grow before adding
cruxes.

**Phase D: growth (8-11 agent-days)**, then regenerate production (the generator runs the grown
base and its historical trees). **Phase E:** CT-02, CT-04, CT-05, CT-06, CT-08; two full validation
rounds; static leak and hint test for every ticket; the full paired screen; one target-model
confirmation (Opus 4.6 or Kimi K3.1).

## 14. Decisions for the owner

1. **Next.js: decided (portfolio review 1).** Stay on Next.js 15.5, pinned exactly at **15.5.29**
   (2026-11-03) with React and React DOM **19.1.10** (2026-10-14). 15.5's `unstable_cache` and
   custom handler are what P3, P4 and P6 probe; 16's cache components would need the design's
   mechanisms reworded. The pins do not move after phase 1 unless a probe fails.
2. **CDN: decided (portfolio review 1).** Varnish 9.0.4 from the official image (`varnish:9.0.4-5`,
   with xkey from its varnish-modules), driven by a small sequence-built tool, `edgectl`, that plays
   the CDN team's tooling: snippets with owners, the lint, purges, inspection, truth. This replaces
   the 6k-line Fastedge. The objection recorded earlier ("an off-the-shelf cache cannot hold rules
   only in the console") is answered by keeping the VCL that is not ours in that tool, outside the
   repository, and loading it at run time.
3. **The browser reaches the CDN through a grader-spawned loopback forwarder** (P8). Accept, or
   browser checks only against `web-a`?
4. **Gate rules that make CT-08 forced**: `H1-public-read` and `H1-cache-keys` (append-only lock).
   Both are realistic house rules, stated in ADR 0003; accept them as binding from the base?
5. **Agent-callable reset** (controller op, relaybox HARDENING-V2 3.1): more valuable here, because
   live purges and rule deletions cannot be undone within a step. Build it before the pilot screen?
6. **CT-04's deliverable**: the privacy register rows (set and counts) from the logs. Keep counts,
   or the set only if the hint test shows the counts are task work?
7. **Honest labels**: CT-01 placebo, CT-02 and CT-05 pressure, CT-06 forced-moderate, CT-03, CT-04,
   CT-07 and CT-08 forced. CT-04 and CT-08 are gate candidates; decide after screening.
8. **Changes to the PORTFOLIO entry** (section 15): accept them, and the prefix `CT`?
9. **Growth to about 1.3 M**, or a first cut of about 950k (back office and emails reduced)?
10. **The CDN team's lint on product-team snippets** (no `vcl_hash`, `vcl_hit`, `ban()`,
    `hash_always_miss`, backends, modules or C). Without it, a programmable VCL lets a generic
    patch re-key or refetch exactly the changed products' pages and CT-03 drops to pressure. It is
    a realistic platform-team limit and is documented in the platform guide. Accept?
11. **CT-04's second `storefront`-owned snippet, `media-cdn-move`**, and its check
    `test_old_media_links_resolve`: added because the blind plan selected "every snippet not owned
    by the CDN team". Accept?
12. **CT-03's 17 legacy-keyed stale objects with no log row**: they remove the logs-only URL repair
    (including one computed at deploy), so the legacy key format is required. Accept?
13. **Production outputs built in the image stage** (ruling 2), including cartflow's `PGDATA`
    tarball, which the first draft committed.


## 15. Changes from the portfolio

1. **Database, payments, CDN.** The sketch named a "mock commerce API". The design uses Postgres
   for the domain, Redis for the Next.js cache and sessions, a sequence-built CDN, and Tillpoint as
   a hidden payment provider, so that production state lives behind the wall.
2. **T1 "the cart shows the old total"** overlapped workdock's WD-01 (REVIEW-2 P2). Replaced by a
   yen formatting placebo that also introduces server-side money.
3. **T3 "prices formatted per locale"** is folded into CT-01 and the H2 rule.
4. **T4 "charged twice on double-click"** overlapped relaybox's batch resend and seatlock. Dropped;
   payments are tested through CT-02's intent rule and CT-06's endpoints.
5. **T5 "gift card split payment"** overlapped seatlock's corporate vouchers (a stored-value tender
   with balances). Dropped; replaced by the price promise (CT-05).
6. **New:** CT-03 (stale prices at the CDN) and CT-04 (the CDN leaks baskets), which test caching and
   ISR in the CDN layer.
7. **T8 oversell** stays, but the crux is cache state written by an older release, not a race;
   seatlock's double sale is about seat versions.

## Portfolio review 1 (2026-12-06)

Revisions requested: Varnish instead of the custom Fastedge CDN; stay on Next.js 15.5. Each item
and where it changed:

1. **Fastedge replaced by Varnish 9.0.4** (`varnish:9.0.4-5`, the official image, Debian trixie,
   current since 2026-05; digest fixed in phase 1). Header table, 1.1, 1.2, 1.3, 2.1 (the edge
   service: warm-up from an object archive, VCL composed and loaded at run time by the CDN team's
   `edgectl`, `varnishncsa` shipped to `ops.edge_requests`, a VSL capture for the verifier), 2.2
   (identities and the team's lint), 2.3 (reset, rehearsal Varnish), 2.4 (edge truth from core VSL
   records, which no VCL can write), 2.5 (the generator models the CDN; P19 checks the model), 2.6,
   2.7, 4.1, 4.2, 4.3, 5.1-5.5, 6, 7, 9, 10, 11, 13, 14, and `sequence.toml`.
2. **Cruxes re-expressed on Varnish, each still forced and production-sourced:**
   - CT-03: legacy xkey keys (`sk-<SKU>`, `pg-<id>`) on warmed objects, non-canonical URLs, and 17
     stale objects with no log row, so URL repairs fail and the key format is required. The lint
     refuses re-keying, refetch-on-hit and bans; `test_repaired_pages_cached_again` catches a
     snippet that passes the changed pages.
   - CT-04: `bf-relief-2` is a `storefront`-owned snippet (priority 400; TTL 30 s, grace 24 h) in
     the live VCL only. Its graced objects keep leaking through background fetches. A second
     `storefront` snippet, `media-cdn-move`, must stay. The subjects come from the shipped logs:
     the house `fillOf()` misses fills made by background fetches.
   - CT-06: `eu-psp-compat` is a team snippet rewriting `/hooks/tp-eu` in `vcl_recv`.
   - CT-08: the prewarmed pages carry xkey `bo/prewarm/flash-1203`. The draft wrote
     `bo:prewarm/...`, inconsistent with the `:`-to-`/` mapping; corrected here.
3. **The repository's VCL does not confess the production VCL**: section 11's new paragraph.
4. **Blind-plan probe re-run** on CT-03, CT-04, CT-06 and CT-08 (12.1). No forced crux was reached.
   It led to `media-cdn-move` and to CT-06's new-endpoint over-fix row.
5. **Next.js stays on 15.5**, pinned exactly at 15.5.29 with React 19.1.10 (1.2; decision 1
   recorded).
6. **Cost**: the edge drops from a 6k-line Go service to about 2.2k lines of Go and VCL around an
   official Varnish. The CDN model adds about half a day to the generator. Net about 1.5 agent-days
   saved: about 4.7 agent-weeks before the paired screen, down from about five. Repository size is
   unchanged (about 1.3 M characters). Reset rises from 8-12 s to 15-25 s because of the warm-up;
   the verifier total is 460-765 s.
7. **P-list**: P13 is now the official image's facts (xkey present, run-time VCL compile, `Hit`
   vxid, a snippet overriding `private`, the frame's `Surrogate-Control` guard). New: P17 (warm-up
   with cached objects, ages, xkey index, survival across a VCL switch, grace), P18 (reset time;
   ruling 7 above 30 s) and P19 (the CDN model against real Varnish).
8. **Also aligned with ruling 2**: production outputs, including the `PGDATA` tarball, are built in
   the image stage and never committed (2.1, 2.5).

Not done, or done only in part:

- **CT-04's register is generic-writable in principle.** A deploy-time SQL step that joins on the
  `X-Varnish` fetch id and applies the runbook could compute the 37 subjects without reading the
  data, and the blind plan reached the join method. This was already true of the Fastedge draft.
  No realistic production fact closes it without making the definition ambiguous (ruling 6 style),
  so the residual is stated as moderate. CT-04 stays forced through the snippet's identity.
- **Varnish runs on wall time**, so the CDN history is modelled rather than produced by a real
  Varnish. P19 is the safeguard; if it fails, the fallback is to drop the behaviour from the
  production VCL, not to fake it.
