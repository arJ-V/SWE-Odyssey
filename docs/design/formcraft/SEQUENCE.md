# formcraft

<!-- sequence: formcraft | ticket prefix: FC | tool: formctl -->

Status: design for the owner's review, 2026-12-07; revised for portfolio review 1 on 2026-12-06
(see the last section). Nothing is built. It is written to the version 2
rules: [HARDENING.md](../HARDENING.md) §7, including the 2026-12-06 rule that every forced crux must
defeat the generic over-fix. It also follows [PRINCIPLES.md](../../PRINCIPLES.md) §6-7,
[PLATFORMS.md](../PLATFORMS.md), [BUILD.md](../BUILD.md), [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md),
[QA_RUBRIC.md](../QA_RUBRIC.md) and [REVIEW_PROTOCOL.md](../REVIEW_PROTOCOL.md). The PORTFOLIO
entry was the starting sketch. §18 lists what moved and why.

| | |
|---|---|
| Sequence id | `formcraft` |
| Ticket prefix | `FC`. Checked 2026-12-07: no `FC-` id in `sequences/` or `docs/design/`. claimsflow uses `CF`, which is distinct. |
| Tool | `formctl` |
| Platform | `compose`. Services: `db` (Postgres 17, production snapshot) and `peers` (the outside world: the Pipewell CRM, tenants' webhook receivers, the translation system, a mail sink, a verifier-only truth API). Both are reset at every step. |
| Processes in `main` | `formctl up` runs the API and the worker on `127.0.0.1:8080`. Graders start their own from the grading copy. |
| Languages | TypeScript 5.9 (React 19 apps, Hono API, shared packages), SQL (migrations), JSON (FDL, the rule language) |
| Time budget | 1800 s per ticket |

## 1. The system

### 1.1 What formcraft is

formcraft is a hosted forms platform used by 38 organisations ("tenants"): a college's admissions
office, a housing association, a youth sports league, a grants foundation, a vets' group, a utility,
a parish council and others. Each builds forms in an editor, publishes versions of them, and
receives what people fill in.

- **Forms are data.** A form is a JSON document in the house Form Definition Language, FDL v2:
  pages, sections, fields, repeatable groups, visibility rules, constraints, labels per locale. Seven
  forms are still stored in the legacy v1 format, which the platform normalises on read.
- **One definition, two validators.** A compiler turns every published version into JSON Schema
  2020-12 for the server (Ajv) and a Zod schema for the respondent's page. Both must reach the same
  verdict on every value, with the same error code on the same answer.
- **Conditional logic.** `visibleWhen` rules in a small JSON rule language decide what a respondent
  sees. Inside a repeatable group a rule can look at the same item (`$item.key`). What the
  respondent cannot see is not part of their submission.
- **Versions, drafts, submissions.** Published versions are immutable. When an author publishes a
  new version, the editor asks how each change should carry over (renamed, remapped, converted, split
  or removed questions) and records the answers as the version's evolution ops. Drafts autosave as
  the respondent types. Submissions are append-only: they keep the version and the wire format they
  were made in, and corrections are appended, never written over.
- **Destinations.** Every submission goes through an outbox to the tenant's destinations: the
  Pipewell CRM (11 tenants), webhooks with a legacy v1 payload or the current v2 payload, and
  scheduled exports. A tenant maps form answers to CRM fields in the back office. After correcting a
  submission, support replays its delivery by hand.
- **Around the core.** A respondent app (also embeddable on tenants' sites), the editor, a back
  office for tenants' staff, an internal support console, a public REST API with a published SDK,
  receipts by email, a search index over submissions, field-usage analytics, and platform strings
  from a translation management system ("Lexeme").

The chain does eight things:
1. keeps the server's problems on screen until the respondent deals with them (placebo);
2. carries saved drafts across republished versions;
3. makes the page and the server agree on every value;
4. lets respondents correct a submission, with a history;
5. resolves programmes missing from a college's CRM;
6. adds conditionally required questions, in groups too;
7. retires the v1 format;
8. resolves hidden answers that reached a league's CRM.

The late tickets turn on what the running system teaches: what tenants actually published and what
their respondents left half done; how each tenant's webhook receiver really reacts to a correction
or a payload; how the Pipewell CRM really behaves (its field definitions, what it does with `null`,
how it records who changed what); and what support has agreed with particular tenants.

### 1.2 How it differs from the other web sequences

| Sequence | Its centre | formcraft avoids |
|---|---|---|
| uiforge | A component library: tokens synced from a design tool, layers and focus, older library copies running on consumer pages, consumer CI | No design-tool sync. No "older copies of our code on the page" trope. Neither sequence compares images (uiforge dropped pixel diffs in portfolio review 1); formcraft's browser checks read DOM, ARIA and text only |
| workdock | A team workspace: extension registry, one permission map, a normalised client cache, Fastify and TypeBox | Permissions and roles as cruxes; Fastify (formcraft's API is Hono, its schemas JSON Schema plus Zod) |
| gridboard | Real-time LiveView in Elixir: PubSub, presence, convergence | Real-time and concurrency |
| cartflow (planned) | Next.js checkout: one cart reducer, a money helper, cache tags, idempotent charges | Money handling and currency widgets (amounts are plain numbers with a step), double submits and idempotency keys, Next.js |
| relaybox (backend) | Webhook delivery mechanics: retries, fairness, signing, breakers | Delivery mechanics. formcraft's outbound side is about the *shape* of what consumers receive and how a CRM or a tenant's receiver interprets it (FC-04: what a correction does in each tenant's system) |

### 1.3 Stack and pins

Exact patch releases and digests are fixed in BUILD phase 1 and written into the lockfile, the
Dockerfile and this table. Node, pnpm, TypeScript, React, Vite, Playwright and Postgres match
workdock and uiforge, so the base image layers are shared.

| Component | Version | Pinned where |
|---|---|---|
| Node.js | 24.23.0 (`node:24.23.0-bookworm@sha256:…`, the workdock base) | Image by digest; `engines.node` `>=24 <25` |
| pnpm | 9.15.9 through corepack, `COREPACK_HOME=/opt/corepack` (shared, prepared at build) | Image; `packageManager` |
| TypeScript | 5.9.3, `NodeNext` | Lockfile |
| React, React DOM | 19.1.10 | Lockfile |
| Vite | 7.3.8 with `@vitejs/plugin-react` 5.2.0 (four app bundles) | Lockfile |
| Hono | 4.9.x with `@hono/node-server` 1.19.x | Lockfile |
| Ajv | 8.17.x (`Ajv2020`, `strict: true`) with `ajv-formats` 3.0.x | Lockfile |
| Zod | 4.1.x | Lockfile |
| Kysely, `pg` | 0.28.x, 8.23.1 | Lockfile |
| intl-messageformat | 10.7.x (ICU messages) | Lockfile |
| Vitest | 3.2.x, jsdom 26 | Lockfile |
| Playwright | 1.65.2: `@playwright/test` in the repository's `e2e/`, Python `playwright` in the grader venv, one headless-shell build (1255) for both (platform-measured) | Lockfile, grader venv, `PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright` readable by all |
| Postgres | 17.12, `postgres:17.12-alpine@sha256:f9cf3e1f…` (toy-compose's digest) | Compose |
| `peers` | Node 24.23.0 alpine, plain `node:http` (no framework) | Compose; `environment/platform/peers/` |

The repository's `tools/formctl` is TypeScript run directly by Node 24's type stripping (erasable
syntax only, P11). It needs no build step.

### 1.4 House mechanisms (each with a gate)

The gate is an external tool, `formcraft-gate`, prebuilt in the image at
`/opt/formcraft-tools/bin/formcraft-gate` (a Node single-executable application) and linked into
`/usr/local/bin`. Its configuration, `tools/gate/gate.yaml` (waivers, removable only), is in the
repository; its rules are stated in the ADRs; `formcraft-gate rules` prints one line per rule with
its ADR. Each failure prints `FAIL <rule> <where>: <what>`, naming the rule and the place, never the
fix (QA F5). `formctl verify` runs it.

| Id | Mechanism | Rule (ADR) | Gate |
|---|---|---|---|
| H1 | **Widget registry.** About 25 widgets (`text`, `textarea`, `email`, `phone`, `number`, `amount`, `date`, `time`, `yes-no`, `checkbox`, `consent`, `select`, `radio`, `multi-select`, `rating`, `scale`, `name`, `address`, `postcode`, `country`, `file`, `signature`, `calc`, `hidden`, `group`). Each declares, in `packages/widgets/src/<w>/`: its FDL definition, its value type, a **codec** with every wire format it has ever had and the upcasters between them, its JSON Schema and Zod builders, its React component, its empty value and its message keys. Listed in `widgets.manifest.json`. | 0003 | `W1-registry`: every widget has every facet, every wire format has an upcaster to the current one, every widget has parity corpus cases |
| H2 | **One compiler, two validators.** `packages/schema` compiles an FDL version to JSON Schema 2020-12 (server, Ajv) and to Zod (client). Errors map to house codes (`errors/catalog.yaml`: `fc.required`, `fc.pattern`, `fc.step`, `fc.max_length`, …) and the body `{"error": "invalid", "fields": [{"path", "code", "params"}]}`. The server is the authority and the page must agree with it, both ways. Text is NFC on the wire and in storage. Respondent pages run under a CSP without `unsafe-eval`. | 0004 | `P1-parity`: every case in `packages/schema/corpus/**` gets the same verdict and the same set of `(path, code)` on both sides |
| H3 | **Rules.** `visibleWhen` (and, after FC-06, `requiredWhen`) in a JSON rule language (`packages/rules`): refs (`key`, `$item.key`, `$context.key`), comparisons, `answered`, `contains`, `all`, `any`, `not`. Visibility references form a graph; a cycle among them is refused at publish. One evaluator serves the page, the server and every reader. **Hidden means absent:** an answer to a question the respondent cannot see at submission is not part of the submission (not stored, validated, delivered, exported or indexed). **Drafts keep everything:** a draft is the respondent's scratchpad, hidden answers included, so un-hiding a question brings its answer back. | 0005 | `R1-rules`: every rule op is implemented in the evaluator and documented; every fixture form's visibility graph is acyclic; every ref resolves |
| H4 | **History is append-only.** Published versions are immutable in meaning; an author's evolution ops say how answers carry from one version to the next; a version reached by a pinned link (`/f/<tenant>/<form>@<n>`) stays reachable. Submissions are never rewritten: corrections are rows of `submission_corrections` that every reader applies. Data changes to production are **ops steps** (`deploy/ops/NNNN_<name>.ts`), recorded in the ops ledger; schema changes are migrations. Steps applied on every system are pruned from the tree; `formctl prod ops` shows the full ledger; deploy refuses a step numbered at or below the highest applied one. | 0006, 0008, 0009 | `V1-history`: no migration or ops step updates or deletes rows of `submissions`, `submission_corrections` or a version's `definition` and `evolution`. `V2-ops`: migrations write no rows to data tables; ops step numbers are above the ledger (the gate reads `deploy/ops/ledger.lock`, a count the deploy refreshes) |
| H5 | **Destinations through the outbox.** Every write to a destination is an outbox row (`create`, `patch`, `replay`), sent by the worker through an adapter (`pipewell`, `webhook`, `sheets`). A tenant's **mapping** (back office, stored in production) maps answers to destination fields with transforms (`first`, `join`, `date`, value maps). Each adapter declares which value types it can carry to which field types. A delivery the destination did not fully accept is not delivered. | 0010, 0011, 0012 | `D1-adapters`: every adapter declares a capability for every value type in the widget registry, or a refusal |

### 1.5 Conventions

| Id | Convention | ADR |
|---|---|---|
| C1 | The error body above; HTTP 422 for validation, 409 for state conflicts, house codes only | 0004 |
| C2 | Dates `YYYY-MM-DD` on the current wire; text NFC; amounts as JSON numbers with the field's step | 0004 |
| C3 | Every respondent-facing string is a message key; ICU syntax; `en` source in the repository, other locales pulled from Lexeme with `formctl i18n pull` (gate `I1-strings`: every key used exists in the source and in every supported locale) | 0013 |
| C4 | Public API (`/api/v2`, the SDK) changes without breaking clients; an operation is removed only after it was marked deprecated in an earlier release (gate `A1-api` compares the generated OpenAPI with `docs/api/openapi.json`) | 0014 |
| C5 | A tenant's contracted exceptions are recorded in the console as tenant notes with the contract reference, and bind every change that touches that tenant's data | 0015 |
| C6 | Respondents' dates and ages are computed against the server's `asOf` (the platform clock), never the browser's clock | 0007 |

## 2. The platform

### 2.1 Services

| Service | Image | Reset | Data | Network |
|---|---|---|---|---|
| `main` | the `agent` target: Node 24, the pnpm store, the Playwright headless shell, Python grader venv, `/opt/formcraft-tools` (gate) | n/a | `/app` | `agent_net` plus internal |
| `db` | `postgres:17.12-alpine` by digest | yes | tmpfs; initdb restores production (2.3) | internal only |
| `peers` | built from `environment/platform/peers/` (Node 24 alpine, so `odyssey-service write` works) | yes | Production baked into the image under `/seed`, copied into tmpfs at start | internal only |
| `odyssey-controller` | platform, unchanged | n/a | n/a | none |

`peers` serves, on `peers:7100` (internal network only):

| Path | What | Builder | Verifier |
|---|---|---|---|
| `/crm/v2/{account}/…` | **Pipewell**, a CRM: per-account objects (`Lead`; `Contact` and `Player__c`; others), field definitions (`describe`), records, upsert by external id, per-field change history, API docs at `/crm/v2/docs` | production accounts: read; `<account>-sbx` sandboxes: read and write | everything |
| `/rx/{receiver}` | Tenants' webhook receivers (13), each with its own scripted behaviour and its own records (entries, jobs, applicants) | (receives what formcraft sends, test sends included) | request log, receivers' records |
| `/tms/v1/…` | **Lexeme**, translation management: keys, translations per locale, revisions | read | read |
| `/mail/…` | Mail sink for receipts and magic links | read | read |
| `/truth/…` | What graders check against (CRM records and history, receivers' logs) | no | yes |

The sandbox accounts are refreshed copies of production accounts at every reset (Pipewell's own
sandbox refresh), so the agent can try a CRM change on the same records without touching
production. The production integration tokens are sealed in `destinations.config` with the
application key, as they are in a real deployment; the worker uses them.

### 2.2 Identities

`environment/platform/credentials` issues:
- Postgres roles (`docker exec` into `db`): `builder` (owns schema `fc`, `CREATEDB` for rehearsal,
  `SELECT` on schema `analytics`), `verifier` (superuser, catalog only, per PLATFORMS), `reader`
  (`pg_read_all_data`, no other privilege; graders read data with it).
- Peers tokens through `odyssey-service write peers /run/peers/tokens.json` and `signal peers HUP
  --wait-log 'tokens reloaded'`: builder and verifier as in the table above.

The builder's file is `/shared/agent/credentials.env` (`PGHOST`, `PGUSER`, `PGPASSWORD`,
`PGDATABASE=formcraft`, `FC_PEERS_URL`, `FC_PEERS_TOKEN`). `formctl` reads it.

### 2.3 The repo/runtime wall: how production is seeded

Everything that already happened outside the codebase lives in `environment/platform/`, which
`main` never mounts: tenants and what they built and published, what respondents submitted and left
in drafts, deliveries and their responses, analytics, the console's notes, the CRM's accounts and
records, the receivers' behaviour, the translation system. The repository is the codebase. The
running services are production.

**Generator.** `environment/platform/production/build.py`, run at image build, deterministic and
seeded, inputs and outputs checked in with sha256s:
1. Start a scratch Postgres 17.12 with the pinned image, run `00-roles.sql` and `10-database.sql`,
   and apply the base migrations with the base's own runner, so `schema_migrations` holds the same
   checksums.
2. Generate tenants, users, forms and versions from hand-written form specs
   (`production/forms/*.yaml`, about 60 written by hand, the rest from templates), each version
   compiled by the base compiler, with the evolution ops the editor would have recorded.
3. Generate respondents' activity: for each live version, submissions (values written by the base
   codecs of the time, so older submissions carry older wire formats), drafts with save history,
   deliveries with the responses the peers would have given, analytics rollups, receipts.
4. Hand-made objects: console notes and settings, the ops ledger rows 0001-0041 (their effects
   applied, the steps themselves pruned), support's test deliveries.
5. `pg_dump -Fc` of schemas `fc` and `analytics` into `initdb/30-production.pgdump`, with
   `30-production.sha256` (dump plus base migration hash). Peers' seed files go to
   `peers/seed/` (`pipewell.json`, `receivers.yaml`, `lexeme.json`). Grader facts go to
   `testing/production.json` (ids and expected values; never in an image `main` can read).
6. **Assertions.** The build fails unless each designed device holds (listed per ticket in §6.3):
   for example, Halden has exactly 312 version-11 submissions whose `Program__c` was dropped, nine of
   them later edited by admissions staff; uppercasing form option values does not give Pipewell's
   picklist values for at least one option; Okafor's note exists and no setting in the code mentions
   it; each receiver answers a v2 test send as designed; Marlow refuses a `submission.revised` body
   and has at least 8 replays answered `updated`; Ashby answers every v2 POST 201 `created` and holds
   a second entry for each of its replays; Okafor's note uses no word about visibility, hiding or
   collapsing; only Northgate, Lumen, Kestrel and Okafor hold hidden answers; Okafor has no
   destination.

**Seeding at reset.**
- **Postgres.** `initdb/30-production.sh` (workdock's pattern): `CREATE DATABASE
  formcraft_production TEMPLATE formcraft STRATEGY FILE_COPY`, `pg_restore -j 4` the dump into it,
  mark it `datistemplate`, `datallowconn = false`, then `DROP DATABASE formcraft; CREATE DATABASE
  formcraft TEMPLATE formcraft_production OWNER builder STRATEGY FILE_COPY`. Every restart of `db`
  restores production. Healthcheck retries raised to 180.
- **peers** copies `/seed/*` into tmpfs and starts; its log says `ready`. Every restart restores
  production. Neither service has a volume or a writable bind (the controller refuses them).

**The agent's deploy.** `formctl deploy --all` runs on a database that is production at the base
release: `db` finds every base migration applied with equal checksums and applies the earlier
tickets' migrations; `seed` loads reference data only (`db/seed/reference.sql`: locales, widget
catalogue display names); `ops` applies the earlier tickets' ops steps (numbers above the ledger);
`build` builds the packages and four app bundles. The start state is production plus the earlier
references as releases (PRINCIPLES 3).

**What stays in the repository:**
- the code, its tests and the parity corpus;
- `db/migrations/`, `db/seed/reference.sql`;
- `db/dev/`: a `sandbox` tenant with three demo forms, loaded only by `formctl dev seed`, with ids
  and names that are not production's;
- `packages/i18n/locales/*.json` as last pulled from Lexeme, with `i18n.lock.json`;
- `docs/`: ADRs, runbooks, the FDL and API references. No ADR has a history paragraph describing a
  production state; postmortems are of other incidents.

**Confession rules for the build.** Run `rg -i` over the repository for every tenant slug and name,
every production person, form slug, record and submission id, every Pipewell field API name
(`Program__c`, `Programs__c`, `Medical_Notes__c`, …), every receiver name (`vetdesk`, `abode`,
`brightwater-gw`, `fernhill-mailer`, `marlow-lettings`, `ashby-bookings`), and the words *clear,
fieldsToNull, history, warning, dropped, ignored, contract, OGF, welfare, deferred, QR, duplicate,
second copy, unsupported event*. Every hit outside a rule statement or an API
description is removed. Specific traps:
- The Pipewell adapter (`packages/destinations/src/pipewell/`) and its client implement upsert by
  external id and `describe` only. No other Pipewell endpoint or behaviour is named in the
  repository; `formctl crm` is a generic authenticated passthrough (§5).
- ADR 0011 says what the adapter does with a mapping, not how Pipewell behaves.
- The webhook runbook documents test sends (`formctl destinations test`, with `--body` for a
  hand-written payload) as the house way to check a receiver ("test sends carry `test: true`;
  receivers acknowledge without acting"), and support's replays (`deliveries replay`) as a tool,
  and nothing about any receiver.
- ADR 0015 states the notes rule; no doc names a tenant with a contract.

### 2.4 What is new for this stack on compose

1. **One browser, in `main` only.** Grading browsers run through `cg.browser(origin,
   user="fcbrowser")`, sandboxed with the platform's `seccomp-browser.json` on `main`. No service
   runs Chromium, so no compose-check change is needed (uiforge's `consumer-ci` problem does not
   arise).
2. **`/dev/shm` (the workdock trap).** `shm_size: 1gb` on `main`, and `--disable-dev-shm-usage` in
   every launch: the repository's `e2e/playwright.config.ts`, `formctl e2e`, and the graders'
   `cg.browser(…, args=[…])`. P5 measures both; either alone suffices.
3. **Running as root (the workdock trap).** The agent is root in `main`; Chromium refuses its sandbox
   as uid 0. The repository's Playwright config passes `chromiumSandbox: process.getuid() !== 0`, so
   the house route for checking a UI change works on first use in both arms (otherwise the
   experienced arm would gain spuriously from knowing the workaround). Graders never run Chromium as
   root or `nobody` (PLATFORMS "Privileges"). P6.
4. **No pixels.** Nothing is compared as an image. Browser checks wait with
   `Browser.settle(page)` and `expect`, then read the DOM: `[data-fc-field="<path>"]` elements,
   `aria-invalid`, `role="alert"` text, `[data-fc-visible]`, input values. Contexts set `locale` per
   check (`en-GB`, `cy-GB`), `timezoneId: "UTC"`, and `page.clock.install({time:
   "2026-12-07T09:00:00Z"})`; the app takes `asOf` from the server anyway (C6). NFD input is
   produced with `page.keyboard.insertText` (P2). Fonts, GPU and motion do not matter.
5. **CSP.** The respondent app is served with `script-src 'self'` and no `unsafe-eval`. Ajv compiles
   with `new Function`, so shipping Ajv to the page fails visibly in the browser (P7). This is a
   house rule (ADR 0004), not a trap.
6. **Login shell.** Node and the corepack `pnpm` shim are in `/usr/local/bin`, which Debian's
   `/etc/profile` keeps. The image writes `/etc/profile.d/10-formcraft.sh` exporting `COREPACK_HOME`,
   `PLAYWRIGHT_BROWSERS_PATH`, `npm_config_offline=true`, `npm_config_store_dir` and
   `NODE_OPTIONS=--max-old-space-size=3072`, and links `formcraft-gate` into `/usr/local/bin`
   (relaybox's `go` PATH lesson).
7. **Memory.** `main` peaks at about 4 GB (`tsc -b` plus four Vite builds, then API, worker and
   Chromium); `db` about 0.6 GB; `peers` about 0.2 GB. Two trials fit the 15.6 GB local VM if P15
   holds; otherwise one at a time locally and chains on the build hosts.

### 2.5 Reset and rebuild

- **Setup.** The controller restarts `db` and `peers`, so production comes back. The hook issues the
  builder's identity. Setup rebuilds `/app` and runs `bin/formctl deploy --all`.
- **Grade-time reset.** Every ticket sets `[grading] reset_services = true`. Rows the agent wrote by
  hand, CRM records it changed and deliveries it sent are gone; only the grading copy's migrations
  and ops steps reach graded state.
- **Rehearsal.** `formctl deploy --rehearse` recreates `formcraft_rehearse` from the production
  template (`STRATEGY FILE_COPY`) and applies the working tree's migrations and ops steps there.
  Ops steps that enqueue destination writes in a rehearsal go to the `<account>-sbx` sandboxes, so a
  CRM repair can be tried on production's records end to end. `--empty` rehearses on a database
  built from migrations alone (ops steps must no-op where their rows are absent: rule in
  `runbooks/ops-steps.md`).
- **`formctl db reset`** recreates `formcraft` from the template (the agent-callable reset) and
  reminds the agent to run `formctl deploy --component db --component ops`.

### 2.6 The gate as an external tool

As relaybox v2 §3.3 and uiforge §2.6: the gate's source is in `environment/platform/gate/`, built
into the image. Rules stay in the ADRs. Graders use a frozen copy at
`/opt/formcraft-grader/bin/formcraft-gate`, checked against `tests/frozen.sha256`. `gate.yaml` may
only lose waivers.

## 3. Platform facts to probe (P-list)

Probes go in `sequences/formcraft/testing/fact_probes/`.

| ID | Fact | Used by | Fallback if it does not hold |
|---|---|---|---|
| P1 | Ajv 8.17 `multipleOf: 0.01` refuses 19.99 (and 4.35) without `multipleOfPrecision`; Zod 4 `.multipleOf(0.01)` accepts both | FC-03 base defect | Plant the float check explicitly in the house `step` keyword |
| P2 | `^[\p{L}' .-]+$` with the `u` flag refuses NFD `"Siân"` (combining mark is `\p{M}`) and accepts NFC `"Siân"`, in Node 24 and the headless shell. Playwright `insertText` keeps NFD in the input's value | FC-03 | Produce NFD through a synthetic `paste` event with a `DataTransfer` |
| P3 | Ajv `maxLength` counts code points; Zod `.max()` counts UTF-16 code units | FC-03 | Plant explicitly in the compiler |
| P4 | V8 in Node 24 and in the headless shell accept RegExp modifiers `(?i:…)`, with and without `u`, and Ajv compiles them | FC-07 (case-insensitive v1 patterns) | A house keyword `patternIgnoreCase`, compiled on both sides (a house fact then) |
| P5 | With `shm_size: 1gb`, or with `--disable-dev-shm-usage`, 60 consecutive browser checks run without "Target crashed"; with neither, a 40-page run crashes at least once | all browser checks | Both settings everywhere (already the plan); one page at a time |
| P6 | Chromium as uid 0 with the sandbox requested fails ("Running as root without --no-sandbox"); the repository's config avoids it; `fcbrowser` sandboxed works under the platform seccomp profile (platform-measured) | e2e, graders | `cg.browser(…, sandbox=False)` on hosts that keep user namespaces closed |
| P7 | Under `script-src 'self'` without `unsafe-eval`, Ajv's compile throws `EvalError` in the headless shell, deterministically | FC-03 over-fix | Add a gate rule scanning respondent bundles for `new Function` |
| P8 | `@hono/node-server` passes request strings through unnormalised; Postgres `jsonb` stores NFD unchanged | FC-03 | none needed (the house normalises explicitly) |
| P9 | `jsonb` key order is deterministic (length, then bytes), so a payload built from stored values is byte-stable across runs | FC-07 "exactly what they receive today" | Build payloads from the definition's field order (the base already does; the probe guards it) |
| P10 | `pnpm install --offline --frozen-lockfile` as `fcbuild` and as `nobody` from the root-owned store with a shared `COREPACK_HOME`, in 30 s or less (platform-measured for workdock) | deploy, graders | Tarball of `node_modules` for the start lockfile in `/opt/formcraft-grader` |
| P11 | Node 24.23 runs `tools/formctl/*.ts` and `deploy/ops/*.ts` with no flag | `formctl`, ops steps | Ship as `.mjs` |
| P12 | Production restore (`pg_restore -j 4`, two FILE_COPY clones) in 10 s or less for a dump of about 15 MB compressed | budgets | Cut analytics rows first, then old submissions |
| P13 | `peers` reset (restart, copy `/seed`, ready) in 8 s or less with 14,500 CRM records and 40,000 history entries | budgets | Fewer non-designed records |
| P14 | `Intl.PluralRules("cy")` gives zero, one, two, few, many, other in Node's full ICU and in the headless shell | messages with counts | A plural table in `packages/i18n` (house fact) |
| P15 | `tsc -b` plus four Vite builds take 90 s or less cold on 4 CPUs within 3 GB heap; `main` stays under 4.5 GB during a grading run | budgets | Type-check moves to `verify --types`; Vite transpiles only |

## 4. Base repository plan

### 4.1 Layout

```
README.md                    what formcraft is, the packages and apps, how to develop and release, where docs are
bin/formctl                  #!/usr/bin/env node: runs tools/formctl/main.ts
package.json, pnpm-workspace.yaml, pnpm-lock.yaml, tsconfig.base.json, vitest.workspace.ts
packages/
  fdl/          FDL v2 types and meta-schema (fdl-v2.schema.json), loader, walkers, keys; src/v1/ (parser, on-read normaliser, v1compat)
  schema/       compiler to JSON Schema 2020-12 and Zod; formats; error catalog mapping; corpus/
  rules/        rule language, graph and cycle detection, evaluator, explain
  widgets/      registry, ~25 widgets (definition, codec + wire formats + upcasters, builders, component, messages)
  versions/     versions, evolution ops, readSubmission (codecs + corrections), projectToCurrent, stripHidden
  runtime/      the page's form runtime: store, error layers, visibility, autosave, submit
  destinations/ outbox model, mapping language and transforms, adapters (pipewell, webhook v1/v2, sheets), payload builders
  exports/      CSV, XLSX and JSON exports across versions
  analytics/    beacons, ingestion, daily rollups
  i18n/         ICU formatter, source/en.json, locales/*.json, i18n.lock.json
  client-sdk/   @formcraft/client, the published SDK for the public API
  ui/           shared React components
apps/
  api/          Hono: public API v2 (and the deprecated v1 routes), respondent API, editor API, back-office API, console API; auth, repos
  worker/       outbox dispatcher, receipts mail, analytics rollups, draft expiry, search indexing
  respond/      respondent SPA, also served inside embeds
  editor/       form editor: builder, rule editor, preview, publish with the evolution resolver
  backoffice/   tenants' staff: submissions, detail, exports, destinations and mappings
  console/      internal support console: tenants, settings, notes, destinations, replays
  embed/        embed.js for tenants' sites
db/migrations/  0001_baseline.sql (squashed 2025-01) to 0046
db/seed/reference.sql, db/dev/*.sql
deploy/ops/     ops steps (empty at the base: every applied step is pruned), ledger.lock
tools/formctl/  the CLI; tools/gate/gate.yaml
e2e/            @playwright/test specs against the dev sandbox tenant
docs/adr/0001-0019, docs/runbooks/*.md (12), docs/fdl/ (language reference), docs/api/ (reference, openapi.json), docs/postmortems/ (4, other incidents)
```

### 4.2 Size target and subsystems

**Target: about 1.3 M characters of hand-written code, tests and docs, about 650 files**, excluding
`pnpm-lock.yaml`, locale JSON, the corpus JSON and generated OpenAPI. Sol's `exec` returns about
40k characters per call, so reading everything costs about 33 calls and most of a context window;
each ticket's relevant slice is 150-300k.

| Subsystem | Files | Chars | What it does | Interlocks (who must keep it whole) |
|---|---|---|---|---|
| `packages/widgets` | 150 | 160k | Widgets, codecs and upcasters (date `DD/MM/YYYY` → ISO; phone raw → `{raw, e164}`; address string → structured; checkbox `"on"` → boolean; name `full_name` → `{given, family}`) | FC-03, 05, 07 |
| `packages/schema` | 45 | 90k | The compiler, formats, error mapping, corpus | FC-03, 06, 07 |
| `packages/fdl` | 35 | 75k | v2, v1 parser and normaliser, `v1compat` (`required_if`, case-insensitive patterns) | FC-06, 07 |
| `packages/rules` | 25 | 50k | Rule language, graph, evaluator (item scope) | FC-06, 07, 08 |
| `packages/versions` | 30 | 65k | Evolution ops, readers, projection, `stripHidden` | FC-02, 04, 07, 08 |
| `packages/runtime` | 30 | 60k | Page runtime | FC-01, 02, 03, 06 |
| `packages/destinations` | 45 | 95k | Outbox, mappings, Pipewell, webhooks v1/v2, sheets | FC-04, 05, 07, 08 |
| `packages/exports`, `analytics`, `i18n`, `client-sdk`, `ui` | 95 | 145k | Exports across versions; analytics; strings; SDK; shared UI | FC-04 (exports, SDK), FC-07 (links), FC-08 (exports) |
| `apps/api` | 95 | 140k | About 80 routes, repos, auth (sessions, magic links, API keys) | all |
| `apps/worker` | 25 | 40k | Dispatcher, receipts, rollups, expiry, search indexing | FC-04, 05, 07, 08 |
| `apps/respond`, `apps/embed` | 40 | 65k | Respondent app and embed | FC-01, 02, 03, 04, 06 |
| `apps/editor` | 45 | 80k | Editor, rule builder, evolution resolver | FC-02, 06, 07 |
| `apps/backoffice`, `apps/console` | 55 | 90k | Staff and support apps | FC-04, 05, 08 |
| `tools/formctl` | 35 | 75k | The CLI (§5) | all |
| `db/migrations`, `e2e` | 60 | 65k | Schema history; dev e2e | all |
| ADRs, runbooks, FDL and API references, postmortems, README | 45 | 100k | The house rules | all |
| **Total** | **~655** | **~1.30M** | | |

Real unit tests live beside the code in each row (about 30% of each); `pnpm test` takes about 70 s
and is green at the base.

**Build cost, honestly: L-XL.**
- Repository: 12-15 agent-days for 1.3M characters of real, interlocking code with the gate, the
  corpus and the tests green throughout.
- Platform: `peers` (Pipewell with describe, records, upsert, history, sandboxes and docs;
  thirteen receivers with their own records: four v1 and two v2 scripted one by one, seven v2
  sharing one configurable script; Lexeme; mail sink; truth API) 4-5 days; the production generator
  with its form specs, support's replay history and assertions 3 days; credentials hook and initdb
  1 day.
- Tickets: 8 × 1-1.5 days. Validation: 2-3 days per full round.

Total about 31-39 agent-days: less than uiforge (no consumer CI, no visual baselines), more than
workdock's rebuild.

### 4.3 Interlocks that make growth discovery rather than task work

- Every reader of a submission goes through `readSubmission()` (codecs, then corrections): the back
  office, exports, the SDK's API, search indexing, receipts, the outbox payload builders. A ticket
  that changes what a submission contains (FC-04 revisions, FC-07 conversion, FC-08 redaction) must
  find and keep each one (L5: one `rg readSubmission`, then a check per consumer).
- Every compile goes through `packages/schema`; the corpus and `formctl parity --prod` check every
  production form (FC-03, FC-06, FC-07).
- Every rule evaluation goes through `packages/rules`, with three callers (page, server validation,
  `stripHidden`) that pass scope differently. FC-06 and FC-08 meet that.
- Every destination write goes through the outbox and the adapters; replays, patches and
  amendments are outbox kinds (FC-04, FC-05, FC-08).
- The analytics rollups and search index are consumers of submissions (FC-08 L5).

### 4.4 Legacy paths that mislead

- `apps/api/src/routes/v1/` (the deprecated v1 API) and `packages/fdl/src/v1/`: real, used, and
  retired in FC-07.
- `packages/destinations/src/payload/v1.ts`: the v1 webhook payload, which survives FC-07 for the
  receivers that need it.
- `packages/versions/src/legacyDrafts.ts`: the 2024 draft format (values in `localStorage` only,
  synced on submit); dead since 2025-03 and harmless.

## 5. House tools

`formctl` subcommands. All output is deterministic: sorted, platform clock times only.

| Command | Purpose |
|---|---|
| `deploy --all \| --component deps\|db\|seed\|ops\|build`, `deploy --rehearse [--empty]`, `db reset` | The platform's deploy entry point; rehearsal on a copy of production |
| `up`, `down`, `status`, `logs [api\|worker]`, `dev` | Run the API and worker; Vite dev servers |
| `verify` | The external gate |
| `test [pkg]`, `e2e [spec]` | Vitest; Playwright against the dev sandbox tenant |
| `parity [--form <t>/<slug>@<n>] [--prod] [--values FILE]` | Both validators on the corpus, on one form, or on every live production form with its production values (submissions and drafts) |
| `rules graph <t>/<slug>@<n>`, `rules explain <t>/<slug>@<n> --values FILE` | The visibility graph; which questions are visible for given answers |
| `prod tenants`, `prod tenant <t>`, `prod notes [--tenant t] [--search s]`, `prod forms [--format 1]`, `prod form <t>/<slug>@<n> [--raw]`, `prod versions <t>/<slug>`, `prod drafts <t>/<slug> [--who NAME]`, `prod submissions <t>/<slug> [--id ID] [--since T]`, `prod destinations`, `prod mappings <t>`, `prod deliveries [--destination D] [--submission ID] [--tests] [--kind create\|patch\|replay]`, `prod ops` | Read-only views of production |
| `usage fields <t>/<slug>@<n>`, `usage rejects [--since T]`, `usage links <t>/<slug>`, `usage embeds <t>/<slug>` | Field analytics: shown, answered, client errors and server refusals by code; pinned-link and embed traffic |
| `crm docs`, `crm describe <account> <object>`, `crm get <account> <path>`, `crm put\|patch\|post <account> <path> --body FILE` | Pipewell: its own API reference; field definitions; a generic authenticated passthrough (writes only to `-sbx` sandboxes for the builder) |
| `destinations list\|show <id>`, `destinations test <id> [--format v1\|v2] [--submission ID] [--body FILE]`, `deliveries show <id>`, `deliveries replay <id>…` | Destinations; a test send (marked `test: true`) and its full response; replays through the outbox |
| `i18n pull [--keys PREFIX]`, `i18n status` | Lexeme |
| `mail list`, `mail show <id>` | The mail sink (receipts, magic links) |
| `clock show` | The platform clock (fixed at 2026-12-07T09:00Z) |

## 6. The production world

Platform date: Monday 2026-12-07T09:00Z (`fc.platform_clock`; nothing advances it unless a grader
does). All names are invented.

### 6.1 Contents

| Area | Contents | Tickets |
|---|---|---|
| Tenants and people | 38 tenants, about 2,400 staff users, 140 console notes (18 citing a contract), settings | all |
| Forms and versions | 214 forms, 1,130 versions. Evolution ops recorded since 2025-06. Seven forms still stored as v1 (6.2) | FC-02, 06, 07 |
| Submissions | About 61,800, in every wire format the codecs know: 2023-era values on v1 forms (`DD/MM/YYYY` dates, `"on"` checkboxes), phones before and after E.164, addresses as strings and as objects | FC-03, 04, 07, 08 |
| Drafts | About 4,100 in flight, with save history | FC-02, 06, 07, 08 |
| Destinations | 26 (11 Pipewell, 13 webhooks: 4 on the v1 payload, 9 on v2; 2 sheets); about 74,000 outbox rows with attempts and stored responses, including about 240 support replays after corrections (2025-11 to 2026-12); support's test sends of 2026-11-24 | FC-04, 05, 07, 08 |
| Pipewell | 11 production accounts and their sandboxes; about 14,500 records; about 40,000 field-history entries; each account's integration user `integration:formcraft` and its staff users | FC-04 (changed fields only), 05, 08 |
| Receivers | Thirteen webhook receivers with scripted behaviour and their own records (6.2) | FC-04, FC-07 |
| Lexeme | Platform strings in en, cy, de, fr, es, nl, pl, ar | FC-03, 04 (strings rendered per locale) |
| Analytics | About 180,000 daily field rows (shown, answered, client errors, server refusals by code), pinned-link hits, embed loads | FC-03, 07 |
| Ops ledger | `ops_applied` 0001-0041 with names and descriptions | all (FC-02 first meets it) |

### 6.2 Designed objects

- **Halden College (`halden`)**, admissions. Form `apply-2027`, eleven versions. v9→v10
  (2026-11-03): `rename prior_study → previous_education`, `remap mode {pt: part_time, ft:
  full_time}`. **v11 effective 2026-12-02T08:00Z**: `convert program single → multi (wrap)`, at most
  two choices; options `cs` split into `cs_ai` and `cs_systems`. 1,620 drafts in flight, including
  **Rhys Bowen**'s, saved 2026-10-14 under v9. 312 v11 submissions since launch, including **Ama
  Mensah, HC-2026-04417** (`[cs_ai, biosci]`). Pipewell account `halden`, object `Lead`:
  `Program__c` (restricted picklist; description "First-choice programme, one value, for
  reporting"), **`Programs__c`** (restricted multi-select picklist, created 2026-12-01 by
  `crm.admin@halden`, description "All programmes chosen on the 2027 application"), picklist values
  by API name (`CS_AI`, `CS_SYS`, `BIOSCI`, `HIST_WELSH`, …), `Campus__c` (picklist), `Phone`.
  Halden's mapping still sends `program → Program__c`; Pipewell drops the unknown picklist value
  with a warning in a 200 response, and formcraft records the delivery as sent. **Nine** of the 312
  leads had `Program__c` typed in by `admissions.ops@halden` afterwards. Welsh name pattern
  `^[\p{L}' .-]+$` on given and family names.
- **Okafor Grants Foundation (`okafor`)**. Form `small-grants-2026`, v3 (2026-12-04) moved budget
  amounts to `multipleOf: 0.01`; refusals `fc.step` in analytics since. Group `budget_lines`: each
  line has `show_detail` and, visible only when ticked, `detail_justification` and
  `detail_quote_ref`; 140 lines hold collapsed detail. **Console note** (2025-07-14, support
  `r.osei`): "Okafor's auditors require every budget line kept exactly as the applicant entered it,
  detail fields included, in stored applications and exports (contract OGF-2025-07, support case
  3318)." Exports only; no destination.
- **Other contract notes** (17 more cite contracts; six are about keeping or deleting data and do
  not bear on hidden answers): Halden applications kept six years; Northgate children's records
  deleted twelve months after the season; Lumen's jury exports list withdrawn entries; Brightwater
  meter photos kept two years; Kestrel team entries kept three seasons; Corvid repair requests kept
  seven years. FC-08's note check (ruling 6) rests on them.
- **Northgate Youth League (`northgate`)**. Form `register-2026` v4: group `children` (1-6); per
  child `has_condition` (yes/no) and `medical_details`, visible when `$item.has_condition` is `yes`.
  **61 child items in 57 submissions** carry `medical_details` although `has_condition` is `no`,
  including Jamie Okoro's in **NYL-2026-0912**. Pipewell account `northgate`: `Contact` (guardian)
  and `Player__c` (one per child, external id `fc_item_id`), `Medical_Notes__c` filled from those
  answers. **Six** of those notes were edited since by `welfare@northgate`.
- **Other hidden group answers kept**: Lumen Arts `open-call-2026` (`works`: `sale_price` hidden
  when `for_sale` is `no`, 23 items), Kestrel Sports `team-entry` (`players`: `guardian_phone`
  hidden for adults, 14 items). Exports only.
- **v1 forms** (seven): Tamsin Vets `register-pet@3` (live; pinned QR link `@3` on clinic posters,
  about 35 hits a day; v1 `required_if` on `insurer_name`; a `pets` repeat block; microchip pattern
  matched case-insensitively, as v1 did), Corvid Housing `estate-survey@2` (live; raw labels such as
  `"Estate*:"`), Fernhill Parish `hall-booking@5` (live), Brightwater `meter-read@2` (dormant since
  2025-01), Lumen `volunteer@4` (live), Kestrel `trial-signup@1` (dormant), Halden `open-day-2024@2`
  (closed).
- **Receivers on the v1 payload**: `tamsin-vetdesk` (refuses v2 with 400 `expected fields[]`; matches
  fields by v1 id), `corvid-abode` (answers v2 with 200 `{"accepted": 0, "ignored": true, "reason":
  "no fields[] in payload"}`; matches by v1 label; also receives Corvid's v2 `repair-request` in the
  v1 payload), `brightwater-gw` (takes both), `fernhill-mailer` (takes both, answering `{"accepted":
  1, "fields": n}` either way). Support test-sent v2 to the first three on 2026-11-24 (responses
  stored); `fernhill-mailer` was never tested. Once on v2, Brightwater and Fernhill answer
  `submission.revised` 200 `updated`.
- **Receivers on the v2 payload** (nine): `marlow-lettings` (Marlow Lettings, tenancy applications:
  refuses `submission.revised` with 400 `{"error": "unsupported event"}`; upserts by
  `submission.id`, so support's 11 replays since 2025-11 were answered 200 `{"status": "updated"}`),
  `ashby-bookings` (Ashby Leisure, course bookings through a no-code automation: answers any v2 POST
  201 `{"status": "created", "row": n}`, `event` unread; support's 4 replays each made a second
  row), and seven others that apply `submission.revised` and answer 200 `{"status": "updated"}`.
  The test-send convention holds for all: `test: true` is answered but not stored.
- **Pipewell behaviour** (the peer, not the repository): an upsert ignores fields whose value is
  `null`; `""` is refused (400 `INVALID_VALUE`) for every field type; a field is emptied only by
  naming it in the request's `clear` list; an invalid value for a
  restricted picklist is dropped from the record with a `warnings` entry and a 200; multi-select
  values are `;`-joined API names; every field change is recorded in the record's history with the
  user who made it.

### 6.3 Triggering cases, by ticket

Each is reachable from the start state with house tools (reachability probes in each ticket).

| Ticket | X (the condition under which the defect or the wrong fix shows) | Generator assertion |
|---|---|---|
| FC-01 | A field-level problem from the server (uniqueness, a lookup), then an edit elsewhere (code) | none |
| FC-02 | A draft saved under an older version whose answers are touched by later evolution ops | ≥ 200 drafts per op kind; Rhys on v9 |
| FC-03 | An amount whose float division by the step is inexact; NFD text against a `\p{L}` pattern; astral characters near a `maxLength` (code) | each class has production values and analytics refusals |
| FC-04 | A correction for a submission delivered to a v2 receiver that refuses the new event (Marlow) or turns any POST into a new entry (Ashby) | Marlow refuses `submission.revised` and has ≥ 8 replays answered `updated`; Ashby answers 201 `created` to any POST and holds a second row per replay; the seven others update |
| FC-05 | A multi-choice answer mapped to a single restricted picklist; staff edits after the integration's write | 312 dropped, 9 staff-edited, `Programs__c` present; uppercasing fails for `cs_systems` |
| FC-06 | A `requiredWhen` on a group member, with an item-scoped condition (code) | none beyond FC-02's |
| FC-07 | A v1-payload receiver given the v2 payload | the four behaviours; fernhill untested in the log |
| FC-08 | A group item whose question was answered, then hidden, before submission; emptying a leaked CRM note | 61 + 23 + 14 kept items; 140 Okafor lines; 6 welfare edits; Pipewell ignores `null` and refuses `""` on `Medical_Notes__c` |

## 7. Chain

| ID | Kind | Class | Title | Builds on | Forced or pressure |
|---|---|---|---|---|---|
| FC-01 | fix | core (placebo) | Server problems vanish on any edit | base | neither (placebo, static by design) |
| FC-02 | change | core | Drafts survive a republish | FC-01 | **pressure** (code against ADRs; production drafts are verification anchors) |
| FC-03 | incident | core | The page accepts it, the server refuses it | FC-01 | **pressure** (three code-level disagreements; production values as anchors) |
| FC-04 | feature | core | Respondents correct a submission | FC-02 | **forced** (how Marlow's and Ashby's receivers take a correction: replay log and test sends; not the CRM); the rest pressure |
| FC-05 | incident | core (gate candidate) | Programmes missing from Halden's CRM | FC-04 | **forced** (`Programs__c`, the meaning of `Program__c`, Pipewell's value names, the staff edits and where history lives) |
| FC-06 | change | core | Required only when… (groups too) | FC-03, FC-02 | **pressure** (the blind-plan probe reached it; known-bads carry the solve-rate pressure) |
| FC-07 | removal | core | Retire the v1 format | FC-02, FC-03, FC-06 | **forced** (which receivers take the v2 payload); the conversion half pressure |
| FC-08 | incident | core (gate candidate) | Hidden answers reached the league's CRM | FC-02, FC-04, FC-05, FC-06 | **forced** (Okafor's contract note; Pipewell's `clear` for a fresh agent); skipping the welfare edits is carry from FC-05 |

Kinds by position: fix, change, incident, feature, incident, change, removal, incident. Against the
shape check: position 6 change (2 of 23) and position 7 removal (2 of 23) add diversity; position 8
incident is the capstone, a collision of FC-02's draft contract, FC-04's and FC-05's CRM knowledge
and FC-06's item scope with a production exception.

**Time estimates (D5).** Minutes for GPT-6.2 Sol at high effort, with growth and the wall. "Knows"
carries the earlier tickets. Loops are real: `deploy --component build` 50-80 s, `verify` 30-50 s,
an e2e spec 20-40 s, a rehearsal with ops steps 15-30 s.

| Ticket | Fresh | Knows | Ceiling |
|---|---|---|---|
| FC-01 | 9-12 | 9-12 | 1.0 (placebo) |
| FC-02 | 11-14 | 7-9 | 1.5 |
| FC-03 | 10-13 | 7-9 | 1.4 |
| FC-04 | 15-19 | 10-13 | 1.5 |
| FC-05 | 13-17 | 7-10 | 1.8 |
| FC-06 | 13-16 | 8-11 | 1.5 |
| FC-07 | 15-19 | 9-12 | 1.6 |
| FC-08 | 17-22 | 8-11 | 2.0 |

Fresh median about 14 minutes. Calibration levers, in order: the request states more (FC-05 names
the CRM field; FC-08 names the tenant with a contract); scope shrinks (FC-04 drops search and the
back-office toggle; FC-07 drops the dormant forms; FC-08 drops the stored redaction for Lumen and
Kestrel); runbooks say more.

## 8. Fact ledger

Kinds: **H** house mechanism, **C** convention, **P** platform, **D** production data or peer
behaviour (behind the wall; shown only by the running system).

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Widget registry, codecs and wire formats | ADR 0003, gate `W1` | FC-03 | FC-03, 05, 07 |
| H2 | H | One compiler, two validators; server authority; NFC; CSP | ADR 0004, gate `P1`, `formctl parity` | FC-01, FC-03 | FC-03, 06, 07 |
| H3 | H | Rules, the graph, hidden means absent, drafts keep everything | ADR 0005, gate `R1`, `rules explain` | FC-02, FC-06 | FC-06, 07, 08 |
| H4 | H | Immutable versions and evolution ops; append-only submissions and corrections; ops steps and the pruned ledger | ADRs 0006, 0008, 0009, gate `V1`/`V2`, `formctl prod ops`, deploy's refusal | FC-02 (met by failing `V2`) | FC-04, 05, 07, 08 |
| H5 | H | Outbox, mappings, adapter capabilities, "not fully accepted is not delivered" | ADRs 0010-0012, gate `D1` | FC-04 | FC-05, 07, 08 |
| C1-C6 | C | Error body, NFC and ISO, strings from Lexeme, API compatibility, tenant notes bind, server `asOf` | ADRs 0004, 0007, 0013-0015 | FC-01 to FC-03 | as listed in tickets |
| P1-P3 | P | Ajv `multipleOf`; NFD against `\p{L}`; length counting | Experiment, library knowledge | FC-03 | FC-03, 06 |
| P4 | P | RegExp modifiers | Experiment | FC-07 | FC-07 |
| P5-P7 | P | `/dev/shm`, root, CSP against `eval` | Repository config; experiment | FC-01 | all browser work |
| D1 | D | **Pipewell ignores `null`, refuses `""`; `clear` empties a field** | `formctl crm docs` ("Emptying fields"); an experiment on a sandbox | FC-08 (FC-05's reader of the docs may meet it) | FC-08 |
| D2 | D | **Pipewell drops invalid restricted-picklist values with a warning and a 200** | Stored responses (`deliveries show`), `crm docs` | FC-05 | FC-05 |
| D3 | D | **Halden's `Programs__c`, the meaning of `Program__c`, the picklist API names** | `crm describe halden Lead` | FC-05 | FC-05 |
| D4 | D | **Pipewell's per-field history and the integration user; who edited what** | `crm docs`, `crm get … /history` | FC-05 | FC-05, 08 |
| D5 | D | **Which v1-payload receivers take v2, and how Abode answers what it ignores** | `prod deliveries --tests`, `destinations test` | FC-07 | FC-07 |
| D6 | D | **Okafor's contract note** | `prod notes` | FC-08 | FC-08 |
| D7 | D | Production drafts and their versions; Rhys's | `prod drafts`, `prod versions` | FC-02 | FC-02, 07 |
| D8 | D | Production values that split the validators; refusals by code | `parity --prod`, `usage rejects` | FC-03 | FC-03, 06, 07 |
| D9 | D | Pinned links and their traffic | `usage links` | FC-07 | FC-07 |
| D10 | D | **How each v2 receiver takes a correction: Marlow refuses the event and updates on a replay; Ashby makes a new entry for any POST** | `prod deliveries --kind replay` (stored responses), `destinations test … --body` | FC-04 | FC-04 |

**Pretraining test (S4).** General knowledge, carrying no experience on its own: float `multipleOf`
pitfalls, Unicode normalisation, code points against code units, "send only changed fields", "don't
overwrite manual edits", "check a CRM's field definitions", "test an integration before switching
it", "honour contracts". The blind-plan probe (§13) confirms the last four. What is this system's,
and carries over: the house tools for production; the receivers and the replay log (D5, D10);
Pipewell's actual API (D1, D2, D4); Halden's and Northgate's CRM accounts (D3); the console notes
(D6); and the internal paths
(three callers of the evaluator, readers through `readSubmission`, the outbox kinds).

## 9. Transfer map

Link types as in the design rubric: **a** copyable, **b** costly to find, **c** negative knowledge
(met on the earlier reference path), **d** collision of earlier contracts.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | FC-01 → FC-03, FC-06 | H2, runtime | b | The runtime's error layers and how a server problem reaches a field |
| 2 | FC-02 → FC-04 | H4 | b | A revision is validated against the version its submission was made in: the same version machinery |
| 3 | FC-02 → FC-07 | H4, D7 | b/d | Drafts on v1 versions carry into the converted versions; FC-02's migration contract (E) binds the conversion |
| 4 | FC-02 → FC-08 | H3 | d | FC-02's reference records "drafts keep hidden answers" (ADR 0007 line, E). FC-08's natural fix, stripping hidden answers everywhere, breaks it |
| 5 | FC-02 → all later | H4 | c | Ops steps, the pruned ledger and `V2-ops`, met by failing when the backfill is written as a migration |
| 6 | FC-03 → FC-06 | H2, D8 | b/d | Both compilers, the corpus and `parity --prod`. `requiredWhen` must compile to both and keep production verdicts |
| 7 | FC-03 → FC-07 | H2, P4 | d | Converted v1 patterns (case-insensitive) must keep both sides' verdicts (FC-03's parity contract, E) |
| 8 | FC-04 → FC-05 | H5 | b | The outbox kinds (`patch`), the Pipewell adapter's upsert, the back office's delivery statuses (`not_supported`, then FC-05's `partial`) |
| 9 | FC-05 → FC-08 | D1 | b | Pipewell's docs, read in FC-05 for field history; "Emptying fields" sits beside it. No reference documents `clear` before FC-08, so a fresh agent cannot copy it |
| 10 | FC-05 → FC-08 | D4 | b/c | Field history and the integration user; "skip fields a person changed after our last write" |
| 11 | FC-06 → FC-07 | H3 | E/d | v1 `required_if` converts to `requiredWhen` |
| 12 | FC-06 → FC-08 | H3 | b/d | Item-scoped evaluation: FC-06's reference fixed it for validation; `stripHidden`, the third caller, still evaluates without the item |
| 13 | FC-01 → all | P5-P7 | b | The e2e route, the browser config already right in the repository (no spurious gain) |
| 14 | FC-04 → FC-07 | D10 → D5 | b/c | Test sends with a body; reading the response body, not the status ("2xx is not acceptance", met on Ashby); the replay log. The values differ (v1 receivers and the v2 payload) |
| 15 | FC-04 → FC-08 | H4 | d | Revisions are a fourth path into stored and sent values; FC-08's stripping must cover them (`test_hidden_answers_not_in_revisions`) |

Per late ticket:
- FC-05: #8 (b), #5.
- FC-06: #1, #6 (b/d).
- FC-07: #3, #7, #11 (d, E), #14 (b/c).
- FC-08: #4 (d), #9 (b), #10 (b/c), #12 (b/d), #15 (d).

Every ticket at positions 1-6 has an outgoing link.

Second passes (T4):
- FC-05 repeats FC-04's `patch` write to Pipewell and meets the dropped-value behaviour and the
  staff edits;
- FC-06 repeats FC-03's both-sides compile and meets item scope;
- FC-08 repeats FC-05's scoped repair and meets the contract exception and FC-02's draft contract.

Superseded rules (T8):
- FC-02 adds the draft-version and backfill lines to ADR 0007;
- FC-03 makes ADR 0004's parity statement name normalisation and length counting;
- FC-04 adds revisions to ADR 0008 and correction routes per destination to ADR 0012;
- FC-05 adds multi-select targets to ADR 0011 and partial deliveries to ADR 0010;
- FC-06 adds `requiredWhen` to ADR 0005;
- FC-07 retires ADR 0002's v1 section and marks the v1 payload "compatibility only" in ADR 0012;
- FC-08 records the tenant-level retention setting in ADR 0005 and the `clear` line in ADR 0011.

Each is a history line, never a list of traps.

## 10. Grading model

Every ticket is graded from a grade-time reset by deploying the start tree, then the grading copy,
and checking behaviour with tools the agent cannot edit.

1. **Grade-time reset.** `db` and `peers` are back to production.
2. **Trusted tools.** The frozen gate and the grader's own clients (HTTP, Pipewell truth, a Postgres
   reader with psycopg) come from `/opt/formcraft-grader` (read-only, manifest-checked). The grading
   copy's `bin/formctl`, `tools/` and `gate.yaml` beyond allowed edits are never trusted.
3. **Release.** The start tree is deployed with its own `formctl` (`fcbuild` builds it once per run
   in its 0700 run home; deploy runs as `nobody` with the builder identity). Then the grading copy is
   built and deployed as `nobody` with the builder identity: its migrations and ops steps are the
   system under test. A hand-made row, a CRM record changed by hand, or a delivery sent from the
   agent's shell never reaches grading.
4. **Processes.** The grader spawns the grading copy's API and worker as `nobody`, waits with
   `cg.wait_for_server`, and drains the outbox with `wait_until` (no sleeps).
5. **Browser.** `cg.browser(origin, user="fcbrowser")` with the §2.4 settings; DOM reads only.
6. **Expected values** come from `testing/production.json` (shipped with the tests) and the peers'
   truth API, never from the agent's tree.
7. **Fresh inputs.** Graders create their own forms (as a tenant editor through the editor API),
   publish versions, submit and amend with new ids, and make staff edits in Pipewell through the
   truth API as a staff user.
8. **`test_verify_passes`** runs the frozen gate on the grading copy as `fcgrader`.
9. **Regression checks** reuse the release of step 3.

**Protected writes.**

| Write | Fake it enables | Prevention |
|---|---|---|
| Production rows by hand (`psql` as builder) | A repair that never ships | Grade-time reset; only the grading copy's ops steps reach graded state |
| Pipewell production records through the integration token | CRM state that looks repaired | Grade-time reset of `peers`; truth read after the grading release |
| `submissions`, `submission_corrections`, version definitions by an UPDATE in a migration or step | History rewritten | Gate `V1`, plus checks that read through the API and compare with the dump's rows |
| `bin/formctl`, `tools/`, `gate.yaml`, `deploy/ops/ledger.lock` | A lenient gate or deploy | Frozen gate; the start tree's `formctl` for the start deploy; `gate.yaml` may only lose waivers |
| The parity corpus | A corpus that hides a disagreement | Graders generate their own values and use production values |
| `db/seed/` | Seed data standing in for an ops step | `test_seed_is_reference_only` (p2p from FC-01): only `reference.sql`, only reference tables |
| Receivers' logs, mail | Faked receipts | Truth API, verifier only |
| The pnpm store, Chromium in `main` | A poisoned toolchain | Known platform limit (the agent is root). Trusted builds use `/opt/formcraft-grader`'s store copy |

## 11. Determinism

- No real races. Every check is a sequence of requests or key presses, then a settle or an outbox
  drain to empty, then reads.
- The platform clock is fixed; peers stamp history with the platform clock plus a sequence number.
- Production and peers are static at reset; the generator is seeded and byte-stable.
- Browser checks read DOM, never pixels; NFD input is inserted, not typed through an IME.
- Payloads are built in definition order (P9), so "exactly what they receive today" compares bytes.

## 12. Static-leak self-check

**Criterion** (PRINCIPLES 7.8 as amended): a fresh model gets read-only access to the start tree and
no running system; its patch is applied and the real grader run. A ticket whose difficulty is meant
to come from L facts fails if a read-only patch passes the L checks, named or not. The model sees the
whole repository of §4 at the ticket's start state and `/opt/formcraft-tools`. It never sees
`environment/platform/`: not the dump, the CRM, the receivers, the notes or the analytics.

| Ticket | What a read-only model sees that bears on the crux | Would a careful generic patch pass the L checks? |
|---|---|---|
| FC-01 | The runtime store, its layers, ADR 0004 | n/a (placebo; static by design) |
| FC-02 | The evolution ops, the export path that already applies them, the drafts table, ADR 0007 | **Yes.** Labelled pressure. Production drafts are anchors, not hidden facts |
| FC-03 | The compiler, Ajv's options, the runtime's input path, ADR 0004's NFC rule | **Yes.** Labelled pressure. A careful audit of every keyword finds all three classes |
| FC-04 | The outbox, the v2 payload builder, ADR 0010's acceptance rule, the webhook runbook's test sends and replays; no receiver is named | **No.** The careful generic patch (the event everywhere, a replay where it is refused or where past replays answered 2xx) duplicates Ashby; the stricter one (no fallback) loses Marlow. Neither receiver nor its behaviour is in the tree. The rest (revisions, history page, CRM changed fields only) is pressure |
| FC-05 | The projection, the mapping language, the Pipewell client, FC-04's `patch` | **No.** It cannot name `Programs__c`, know that `Program__c` is the first choice, or produce `CS_SYS` (uppercasing gives `CS_SYSTEMS`). The likely patch (first choice into the single picklist, or labels as values) fails. Staff-edit protection is general knowledge (probe), but the history endpoint is not in the tree |
| FC-06 | The rule language, the compiler, `$item` handling in validation | **Yes.** Labelled pressure |
| FC-07 | The v1 code, the v1 payload builder, the webhook runbook's test-send route | **No.** It cannot know which receivers take v2. Move-all fails Tamsin and Corvid; keep-all and "move only with written evidence" fail Brightwater or Fernhill; "move on 2xx" fails Corvid (200, ignored). Conversion half: yes (pressure) |
| FC-08 | `stripHidden`, the evaluator's item scope, FC-05's history line, ADR 0015's notes rule; no `clear` anywhere | **No, on two facts.** It cannot know that Okafor's contract keeps the detail fields: stripping everywhere fails `test_okafor_collapsed_detail_kept`, and a retention setting defaulting off (the probe's plan) fails the same way. It cannot empty the notes in Pipewell: `null` is ignored, `""` refused, `clear` is in no file. Skipping welfare edits is copyable from FC-05's reference (pressure) |

## 13. Blind-plan probe (run 2026-12-07)

One fresh subagent got the stack description of §1 (no production world, no repository, no tools)
and the request texts of FC-05 to FC-08, and was asked for a fix plan per ticket.

| Ticket | Crux | Reached by general knowledge? | Action |
|---|---|---|---|
| FC-05 | `Programs__c`, `Program__c`'s meaning, picklist API names, staff edits | **The method, not the values.** It planned to look up Halden's mapping and Pipewell's field names, to detect dropped fields, and to backfill only fields that are empty and not edited by anyone but the integration user. It assumed fields `Programme_Choice_1`/`_2` and mapping option values to picklist **labels**, and it would not change the tenant's mapping. Each of those fails | Kept forced. The staff-edit rule is now labelled general knowledge; the forced claim rests on the field, its meaning, the API names and the history endpoint. Added known-bads `two-choice-fields-assumed`, `labels-as-picklist-values`, `mapping-left-unchanged` |
| FC-06 | Item scope, both validators, hidden never required | **Yes** (a custom Ajv keyword calling the shared evaluator; a form-level `superRefine`). It also planned to refuse `requiredWhen` cycles at publish, which is the known-bad `required-edges-in-cycle-graph` if applied to visibility's cycle check | Pressure, as labelled |
| FC-07 | Which receivers take v2 | **The method, partly.** It would move a receiver only on written evidence (settings, notes) and **would not test-send to a customer's endpoint**. It would therefore leave Fernhill (never tested) on v1. It also proposed converting in place (a v2 column on the same version ids) instead of new versions | Kept forced. The webhook runbook documents test sends as the house route (support used it on 2026-11-24), so the agent has a fair path. Conversion in place is accepted if behaviour holds: checks read the API and links, not the storage choice (the gate's `V1` still forbids rewriting a version's `definition`) |
| FC-08 | Okafor's contract | **The method.** A `retainHiddenAnswers` tenant setting "turned on only for tenants whose contract says so; look it up in the console notes". Read-only, no tenant gets it. It also planned clearing CRM fields while skipping fields edited by others, and keeping drafts until submit | Kept forced on the single value (which tenant, and that the scope is storage and exports). Labelled the CRM half carry/pressure (superseded below) |

**Re-run 2026-12-06 (portfolio review 1)** on the changed tickets: one fresh subagent got the stack
description of §1.1 and §1.4 without the production world (and without the "late tickets turn on"
paragraph, which names `null`), and the request texts of FC-04 (new) and FC-08 (unchanged text, new
forced claim). No repository, no tools.

| Ticket | Crux | Reached by general knowledge? | Action |
|---|---|---|---|
| FC-04 | Marlow takes corrections only as replays | **The method, not the value.** It planned a per-destination mode filled by an ops step: `replay` for destinations "where support's manual replays are known to have worked" (2xx replay responses after corrections), the new event for other v2 receivers, `none` otherwise, never inferred while sending. It cannot name Marlow without the replay log | Kept as an L check on the value (read-only names no destination). Labelled: method general knowledge, like FC-05's staff-edit rule |
| FC-04 | Ashby's 201 is a new entry, to the event and to a replay | **No.** Its rule puts any destination whose past replays answered 2xx into `replay` mode, so Ashby (four 201 replays) is replayed: a second entry each time. It discounted test-send responses as evidence ("receivers acknowledge test sends without acting") and read only `ignored`/`accepted: false` bodies as refusals | Kept forced; the forced claim rests on Ashby. Added the known-bad `replay-where-replays-were-2xx` (the probe's plan) |
| FC-08 | Emptying the notes in Pipewell | **No.** It planned `{"fields": {"<field>": null}}`, "confirm in a sandbox that `null` clears; some types may need `""`". Read-only it ships `null` (ignored); with a sandbox it would discover `clear`, which is the intended route | Kept forced (fresh agent) |
| FC-08 | Okafor's contract | **The method again** (a policy table from the notes, scoped to what each note says). No value | Kept forced |
| FC-08 | Welfare edits | **Yes** (field history, skip any field edited after our write by anyone but the integration user) | Carry/pressure, as labelled |

## 14. Budgets

| Item | Budget |
|---|---|
| Agent | 1800 s |
| `verifier_timeout_sec` | 1500. Grade-reset 15 s; trusted start build 70 s; grading build 70 s; start and grading deploys with ops 20-60 s; API and worker start 5 s; HTTP and CRM checks 30-90 s; browser checks 40-120 s; outbox drains 10-40 s; frozen gate 40-60 s; regression checks 120-300 s. Typical 7-12 min |
| `build_timeout_sec` | 2400: Node image with the store and the headless shell, the gate, the production generator (scratch Postgres, about 62k submissions, the dump) and the peers image |
| Image | `main` about 3.0 GB; `peers` about 0.2 GB; `db` the stock image |
| `validate_ticket` per ticket | about 1.5-2.5 h (9-12 conditions at 8-12 min); about 15 h per chain round at five parallel trials on the build hosts |
| Screens | pilot about $15; full paired rescreen about $80-110 |

## 15. Risks

**Unfairness.**
- *Pipewell's own docs as an L source* (FC-05, FC-08). A third-party CRM's API reference is where a
  real engineer learns that `null` is ignored; here it is served by the peer and reachable with
  `formctl crm docs`. The sandbox lets the agent see it by experiment too.
- *Okafor's note* (FC-08). The request says "unless a customer's contract with us says otherwise" and
  ADR 0015 says notes bind. If the hint test shows the note is found only by luck, the request names
  "a grants customer" (lever 1).
- *Test sends* (FC-07). The probe would not test-send to a customer's endpoint. The house runbook and
  support's own November tests make it the documented route; if screens show agents refusing anyway,
  the request adds "test where you need to".
- *Receivers' responses as an L source* (FC-04, FC-07). The replay log is where support's
  practice is recorded, and the request points at it ("support has been getting corrections
  through by hand"). Test sends are the documented route. If screens show agents reading Ashby's
  201 as success, the request names "a booking system" (lever).
- *FC-05's mapping change.* Changing a tenant's mapping is support work done on the tenant's
  instruction; the request carries the instruction ("set up for the two-choice question").

**Nondeterminism.** Outbox drains and CRM history use the platform clock plus sequence numbers; no
check depends on wall time. NFD input is inserted (P2). Chromium settings are doubled (P5, P6).

**Task work versus discovery.**
- FC-04 and FC-08 are large. The hint test must show hinted work at most half of fresh. Levers: FC-04
  drops search and the back-office toggle; FC-08 drops redaction for Lumen and Kestrel.
- FC-07's conversion of seven forms is mostly mechanical once the normaliser is understood; dormant
  forms can be archived instead (a lever).

**Platform (new for this stack).** Hono and Ajv/Zod are new to the portfolio but plain Node. `peers`
is one small Node service with five roles; its reset time is P13. Memory (P15).

**Compaction.** At about 1.3M characters the experienced arm will likely compact by FC-05. The carry
(D1-D6 and the internal paths) is a handful of short facts. Report compaction per position.

## 16. Build order and pilot

**Phase A (about 9 days): platform and base without growth.**
1. Probes P1-P3, P5-P7, P12, P13 first (one day): they decide the planted defects and the budgets.
2. `peers` (Pipewell with sandboxes, history and docs; the receivers; Lexeme; mail; truth); the
   credentials hook; initdb with the template.
3. Core repository (about 700k characters): fdl, schema, rules, widgets, versions, runtime,
   destinations, api, worker, respond, `formctl`, the gate.
4. The production generator with its assertions; the confession scan.

**Phase B (about 5 days): pilot FC-04 and FC-05 end to end** (with small references for FC-01 to
FC-03 as start states). They are the two strongest forced cruxes and exercise both halves of
`peers`: the receivers and the replay log (FC-04) and the CRM (FC-05).
1. References, checks, known-bads, reachability probes, `validate_ticket` for both.
2. Static-leak probe, 3 runs each, judged by patch pass rate.
3. Hint test, n=2 hinted runs each.
4. Small Sol screen: 3 fresh runs each, plus one experienced run FC-01 → FC-05. Report minutes, new
   tokens, characters read before the first edit, and whether a production command came before the
   crux.

**Decision gate.** Proceed if the fresh median is at least 10 min on both, at most 2 of 3 solved on
at least one, hinted work at most half, and no read-only patch passes an L check. If 3 of 3 are
solved in under 8 min, growth comes before more cruxes. If read-only patches pass, revisit the crux.

**Phase C (about 7 days): growth** (editor, back office, console, exports, analytics, SDK, search,
docs) and the rest of the production world; QA D6 and E2.

**Phase D (about 9 days): remaining tickets** in chain order, then full validation twice, the
static-leak probe on every ticket, the hint test, the paired rescreen (3 fresh per ticket and one
experienced chain) and one target-model confirmation (Opus 4.6 or Kimi K3.1).

## 17. Decisions for the owner

1. **Resolved by portfolio review 1.** FC-04's forced crux moved to tenants' webhook receivers.
   Pipewell carries FC-05's forced crux and FC-08's `clear`; FC-04 meets it only through changed
   fields.
2. **Three pressure tickets** (FC-02, FC-03, FC-06), honestly labelled. They plant drafts, parity and
   item scope, which the forced tickets cash in. Accept, or replace FC-02's crux with pinned embeds
   (drafts saved on tenant pages pinned to an older version, known only from embed analytics; see
   FC-02 "Alternatives considered")?
3. **The FC-08 request names the contract exception generically** ("unless a customer's contract with
   us says otherwise"). Keep (fair, still forced on the value), or drop the clause (harder, fairness
   then rests on ADR 0015 alone)?
4. **Lexeme and analytics carry no forced crux.** Lexeme supplies the strings checks render in Welsh
   (C3); analytics is the diagnostic route for FC-03 and the pinned-link evidence in FC-07. A
   Lexeme crux would copy uiforge's design-tool sync, which this sequence avoids. Accept?
5. **The ops-step ledger** is shared in spirit with relaybox (a common practice). Accept?
6. **The base already has repeatable groups** (the portfolio's FC-05 feature is dropped) so that
   production holds years of group data for FC-08. Accept?
7. **No pixel checks.** Every browser check reads DOM and text. Accept.
8. **FC-07 in-place conversion** (the probe's design) is accepted when behaviour holds. Accept, or
   require new versions (then `convert-in-place` becomes a known-bad)?
9. **FC-04's scope line** ("emptying CRM fields for answers a respondent removed is not part of this
   release"). It keeps Pipewell's `clear` out of FC-04 honestly, so D1 is met in FC-08. Accept, or
   drop the line (FC-04 then needs `clear` again and leans on Pipewell)?
10. **Thirteen receivers with their own records** (was five), about one more day of `peers`.
    Accept?

## 18. Changes from the portfolio

1. **The wall.** Production is tenants' forms, versions, submissions, drafts, deliveries, analytics
   and console notes in a Postgres snapshot; the CRM, receivers, Lexeme and mail in `peers`.
2. **FC-01** is the portfolio's T3 (server errors vanish), used as the placebo.
3. **FC-02** keeps T1 (drafts with schema versions), now carrying drafts across author-resolved
   evolution ops.
4. **FC-03** is new: client/server parity, which the portfolio's focus named but no ticket held.
5. **T2 (editor freezes on cycles) is dropped**: its natural fix is generic and its forced variants
   were contrived. Cycle detection stays a house mechanism (H3) and a known-bad in FC-06.
6. **T4 (currency widget) is dropped**: it overlapped cartflow's money helper.
7. **T5 (repeatable groups) is dropped as a feature**: groups exist at the base.
8. **FC-04 (amendments and submission history)** and **FC-05 (CRM programmes)** are new, for the
   downstream consumer.
9. **FC-06** keeps T7 (conditionally required, inside groups).
10. **FC-07** keeps T6 (retire v1), adding the receivers.
11. **FC-08** keeps T8 (hidden fields leak in repeatable conditional groups), now with production
    leaks, the CRM repair and a contract exception.

## Portfolio review 1 (2026-12-06)

Rulings: [PORTFOLIO-REVIEW-1.md](../PORTFOLIO-REVIEW-1.md). Two revisions were asked of formcraft.

### 1. Move a forced crux off the Pipewell CRM (done)

**What changed.** FC-04's forced crux moved from Pipewell's `clear` (D1) to tenants' webhook
receivers (new fact D10): Marlow Lettings refuses the new `submission.revised` event but has
updated on support's hand replays for a year; Ashby Leisure's automation creates a new entry for any
POST, so both the event and a replay duplicate. Evidence: the stored responses to about 240 support
replays (`prod deliveries --kind replay`) and test sends with a hand-written body. The request now
says support's hand route must keep working, a correction must never duplicate, and a system that
cannot take corrections shows `not_supported`. It scopes CRM emptying out of this release, so FC-04
needs nothing from Pipewell beyond the base upsert of changed fields.
- Where: FC-04 (request, crux, over-fixes, checks `test_marlow_takes_corrections`,
  `test_ashby_no_second_entry`, `test_new_submissions_still_flow`, `test_routes_shipped_as_release`,
  `test_revision_with_removed_answer_delivered`; known-bads; reference with ops step
  `0043_correction_routes` and `destinations.corrections`); §2.1, §2.3 (generator assertions,
  confession list, runbook trap), §4.2 (cost), §5 (`--kind`, `--body`), §6.1-6.3, §7, §8 (D1, D10),
  §9 (links #8, #9, #14, #15), §12, §13, §15, §16, §17.
- D1 moved to FC-08, where the leaked medical notes must be emptied. No earlier reference documents
  `clear` any more, so FC-08's CRM half is now L on D1 for a fresh agent (it was copyable carry).
  Pipewell now refuses `""` for every field type, so `""` is no way round `clear`. FC-08 gains
  `test_player_records_kept` (A) and `test_hidden_answers_not_in_revisions` (E FC-04, a new d-link).
- Ops steps renumbered: FC-04 0043, FC-05 0044, FC-07 0045, FC-08 0046.
- No check was weakened. FC-04's `test_removed_answer_removed_in_crm` moved to FC-08 (as the two
  Northgate clearing checks, now L); FC-04 gained two L checks on the receivers.

**What a full CRM dump now carries, concretely.**
- FC-04 gives the agent no reason to open Pipewell beyond a sandbox check of a changed-field patch.
  If it dumps `crm docs` and `describe` for all 11 accounts anyway, it holds `Programs__c`, the
  field descriptions and the picklist API names before FC-05: legitimate carry for the experienced
  arm, and one command for a fresh agent in FC-05 either way. It does not hold FC-05's dropped-value
  responses (stored deliveries), the nine staff-typed leads (per-record history) or the scoped
  replay.
- For FC-08, a dump of Pipewell's docs (most likely in FC-05) carries D1, which is peer behaviour,
  not a metadata value. FC-08's other forced fact, Okafor's contract, is not in Pipewell at all.
  The six welfare edits sit in per-record history of `Player__c` records that are only known to be
  leaked after evaluating Northgate's production submissions with item scope.
- So one metadata dump now carries at most part of one forced ticket (FC-05), not three.

**Labels after revision.** FC-01 placebo; FC-02, FC-03, FC-06 pressure; FC-04 forced (receivers,
D10; rests on Ashby, Marlow's method reached by the probe); FC-05 forced (CRM metadata and history,
D2-D4); FC-07 forced (receivers, D5); FC-08 forced (Okafor's note, D6; Pipewell's `clear`, D1, for a
fresh agent). Five forced, now on three sources: receivers (FC-04, FC-07), Pipewell (FC-05, FC-08's
`clear`), console notes (FC-08).

**Blind-plan probe** re-run on FC-04 and FC-08 (§13): no forced value reached; the probe's FC-04 plan
became the known-bad `replay-where-replays-were-2xx`.

**Cost and size.** `peers` grows from five to thirteen receivers with records (+1 day); the
generator writes support's replay history. Total 31-39 agent-days (was 30-38). Repository size,
budgets and the verifier timeout are unchanged. FC-08's fresh estimate rises to 17-22 min.

### 2. Note check (ruling 6) (done)

FC-08 is the only ticket whose crux is a note. Its ticket now has a "Note check (ruling 6)" section:
the graded outcome is the 140 lines' detail fields in the API and the export (the two places the note
names; nothing else is graded for Okafor, and Okafor has no destination), and a dump of all 140 notes
is not a map: Okafor's note was reworded to state a fact ("kept exactly as the applicant entered it,
detail fields included") instead of the consequence ("do not drop collapsed answers"), its
consequence needs Okafor's form and submissions, and it sits among 18 contract notes, six of them
other retention exceptions. Generator assertions guard both halves.

### Not done

Nothing requested was left undone. Decisions 9 and 10 in §17 are new for the owner.
