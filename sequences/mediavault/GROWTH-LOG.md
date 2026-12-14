# mediavault growth log

One entry per stream of `GROWTH-PLAN.md`, in build order. Sizes are characters of
`environment/repo` without `* 2*` copies and without `__pycache__`.

## Stream 1: Tenant console (2026-12-07)

**Built.** The tenant console: REST API `AdminAPI` (21 routes) on the function `mv-admin`, an audit
trail, and `mvctl tenants|contracts|keys|watermarks` write commands. 33 new files, 1 edited:

| Path | What |
|---|---|
| `common/audit.py` | table `audit`; the one place the console writes tenant records: each change (named attributes, conditional on their values as read) and its audit entry in one transaction; `PROTECTED` (`tenant_id`, `used_bytes`); notes; history and by-operator reads |
| `services/admin/` (12 modules) | `handler` (routing), `tenant_routes` (create, list, show, rename, plan, quota), `contract_routes` (signed date; clauses one at a time, exact wording), `key_routes` (register an existing alias: resolves, enabled symmetric, not another tenant's, tenant has no assets; never created or changed), `watermark_routes` (images by SHA-256 in `mv-branding`, use, clear, show follows the record), `history_routes`, `branding`, `console_input`, `operators` (`X-Operator`, `reason`), `edits`, `plans` (team, studio, enterprise) |
| `deploy/components/admin_api.py` | ORDER 74: table `audit` (+ index `by-operator`), bucket `mv-branding` (versioned), role, function, API, `REVISION` 1 |
| `iam/mv-admin-role.json` | tenants, audit, assets (query only), `mv-branding/watermark/*`, tenant keys (`DescribeKey`, `Decrypt`, `GenerateDataKey`) |
| `tools/console/` (7 files) | `_api` (AdminAPI client, operator from `MV_OPERATOR`), `_show`, `tenants`, `contracts`, `keys`, `watermarks` |
| `bin/mvctl` (edited) | the one registration hook: `console(argv)` loops over `tools/console/*.py`, called first in `main()`; a docstring paragraph after the command list |
| `docs/runbooks/console.md`, `docs/adr/0015-console-audit.md` | rules and the AdminAPI reference; the decision |
| `tests/console/` (10 files) | fakes for DynamoDB (expressions, transactions), S3, KMS; 72 tests: audit, each route family, component vs function routes, role coverage, runbook lists every route, CLI end to end in process, the mvctl hook |

**Size.** 177,011 before (94 files), 342,744 after (127 files): **+165,733**. (The plan's command
with caches: 193,495 before.)

**Budgets (running totals).** Lambda functions 1/9 (`mv-admin`); DynamoDB tables 1/6 (`audit`);
SQS queues 0/2; new LocalStack services none. Also one bucket, `mv-branding`. Base deploy on the
devstack: `state MV-01` deploy 11.5 s (10.2 s before; 60 s budget), `deploy.py --all` again 11.8 s,
`admin_api` 1.5 s. Start states with the golds: MV-04 38.7 s, MV-08 63.8 s (120 s budget).

**Checks (odyssey-build-7, devstack `mvg1`).** `mvctl verify` clean at the base and at the MV-04 and
MV-08 start states. `python3 -m unittest discover tests`: 86 tests OK in the workstation (the gate
test included). pytest is not installed in the workstation; the tests are unittest. End to end on a
dev tenant: create, plan, quota, rename, contract (add, change, remove, signed, history), key
registration (refused for a missing alias, an alias in use, a tenant with assets; a dev key created
with the workstation identity, as account management would), watermark upload with `--use`, a dev
upload's preview stamped with the uploaded image's digest and stored under the tenant's own key,
`use`, `clear`, `tenants activity`. At the MV-04 start (MV-03's gold applied), `mvctl watermarks show`
on the moved production watermark reports it in its new place with its digest. At the MV-08 start
(MV-05's ledger), a quota change left `used_bytes` alone and the ledger kept counting; a quota below
usage was refused.

**Golds.** All eight apply in order (`git apply --check`, then apply). The loop, for every stream:

```sh
SEQ=sequences/mediavault; W=$(mktemp -d)/work; mkdir -p $W
rsync -a --exclude='* 2*' --exclude=__pycache__ $SEQ/environment/repo/ $W/
cd $W && git init -q && git add -A && git -c user.email=x@y -c user.name=x commit -qm base
for T in MV-01 MV-02 MV-03 MV-04 MV-05 MV-06 MV-07 MV-08; do
  git apply --check $OLDPWD/$SEQ/tickets/$T/gold.patch || { echo "$T fails"; break; }
  git apply $OLDPWD/$SEQ/tickets/$T/gold.patch && git add -A && git -c user.email=x@y -c user.name=x commit -qm $T
  echo "$T applies"
done
```

`bin/mvctl` is changed by the golds of MV-02, MV-06 and MV-07; the hook sits between `cmd_dev` and
the top of `main()`, and the docstring paragraph after the blank line that ends their hunks' context,
so later streams should leave those places as they are.

**Leak checks.** The forbidden-string scan (fixed strings, case-insensitive, over the whole
`environment/repo`) is clean. String and number literals of the production generator were compared
with every new file (the generator was read for this only): no tenant, contract wording, duration,
quota or key value appears. One overlap was removed: an example clause name in the runbook and tests
equalled a production clause name, and a test wording resembled a production duration; both were
renamed. Remaining overlaps are generic (field names, `team`/`studio`/`enterprise` plan names, which
the console must know to validate a plan, and incidental numbers). No tool prints a crux in one
shot: there is no cross-tenant listing of clauses or watermarks (`contracts show` and
`watermarks show` take one tenant); `keys list` lists registered aliases. Nothing added names or
touches `mv-legacy-thumbs` or poster frames: the console inspects only images in its own store and
shows any other watermark by location only.

**Interlocks planted** (consumers a ticket must keep whole):

- MV-05 (ledger): `common/audit.py:36` `PROTECTED` refuses any console change to `used_bytes`;
  `services/admin/tenant_routes.py:116` `set_quota` writes `quota_bytes` only, `:89` compares a new
  quota with `used_bytes` (reads it, never writes it); tests `test_audit.py`
  `test_concurrent_usage_change_survives`, `test_admin_tenants.py` `test_quota_change_writes_quota_only`.
  A ticket that makes usage a console attribute, or a console that puts whole records, breaks them.
- MV-05, MV-07 (clauses): `services/admin/contract_routes.py:72` `set_clause` / `:45` `_placed` change
  one clause with a condition on its wording as read; `services/admin/console_input.py:52`
  `clause_text` stores wording exactly (refuses, never trims). The console never interprets clauses;
  a reading in `common/contracts.py` (MV-05's gold) keys on exact wording, which the console keeps.
- MV-03 (watermarks): `services/admin/watermark_routes.py:57` `show` reads `tenant.watermark` on every
  request and keeps no copy; `services/admin/branding.py:69` `held` decides what the console inspects
  (`mv-branding`, which MV-03's gold also adds to `deploy/buckets.yaml` and moves watermarks into);
  `:126` `use` repoints only to images in the store. Test `test_the_view_follows_the_record`.
- MV-02, MV-08 (tenant keys): `services/admin/key_routes.py:80` `register` never creates or changes a
  key and refuses a tenant with assets; `watermark_routes.py:96` `upload` stores through
  `storage.put` (the tenant's key).

**Not done / for later.** `docs/architecture.md`, `docs/data-model.md` and the README's layout do not
mention the console, the `audit` table or `mv-branding` (not this stream's paths; stream 7 or the
integration pass). Delete and restore (MV-07) and the portal do not involve the console.

**Hand-off notes.**

- The render role reads watermarks only where the base and MV-03's gold put them
  (`mv-legacy-thumbs/*`, then `mv-branding/watermarks/*`); images uploaded through the console live at
  `mv-branding/watermark/<tenant>/<sha256>.<ext>`. LocalStack does not enforce role policies, so
  previews stamp correctly (checked), but the policy is narrower than what it reads. The integration
  pass should widen MV-03's gold `Watermarks` statement (or the console's prefix should change with
  it). The prefix cannot be `watermarks/` (forbidden string).
- `admin_api` ensures `mv-branding`; after MV-03's gold the `storage` component also declares it.
  Both are idempotent; the integration pass may drop the component's call.
- Tests load `services/admin` modules by their plain names (`handler`, `edits`, ...) through
  `tests/console/console_env.py` and drop them from `sys.modules` afterwards; later streams' tests
  that import their own `handler` should do the same.
- Console writes go through `mv-admin`, so the builder identity can change production tenant records
  with it (as account management would). The integration pass's deny list for `audit` (its step 3)
  blocks direct writes only.
- Dev tenants: `mvctl tenants create t-dev<name> ...` makes more than `mvctl dev seed`'s one.

## Stream 2: Customer portal API (2026-12-07)

**Built.** The customer portal's API: REST API `PortalAPI` (10 routes) on the function `mv-portal`, a
reader of the catalog and the tenant table, plus a hook through which other components add their own
routes (for stream 4's shares). 30 new files, nothing existing edited:

| Path | What |
|---|---|
| `services/portal/` (18 modules) | `handler` (routing, `Cache-Control: private, no-store`, request id, 500 with the id); routes: `browse_routes` (`GET /assets`: filter by state, media, creation range, updated-since, name, `has` kinds; sort created/updated/name/size; keyset cursor; facets that apply every filter but their own; `GET /activity`), `asset_routes` (`GET /assets/{id}`, `/status` with pending kinds while processing), `rendition_routes` (`/renditions`, `/renditions/{kind}`: 410 retired, 404 unknown/missing), `lookup_routes` (`POST /assets/lookup`, BatchGetItem with unprocessed-key retries), `account_routes` (`/tenant`, `/usage`, `/kinds`); `files` (the one place an asset's files are decided: original + one entry per kind in service whose catalog field the record sets; delivery route, never a key), `registry` (kinds from `profiles.load_all()`, retired from `profiles/retired.yaml` per ADR 0001, per-request cache), `visibility` (`HIDDEN = ("deleted",)` from `assets.STATES`), `library` (Query with a projection built from the registry, creation range pushed down, `one`, `many`), `ordering`, `cursor`, `params`, `dates`, `presenter`, `failures`, `usage`, `caller` |
| `deploy/components/portal_api.py` | ORDER 76: role, function (512 MB, 30 s), API, `REVISION` 1; `contributions()` collects `PORTAL_ROUTES`/`PORTAL_REVISION` from other component modules (refuses collisions, routes onto mv-portal, missing revision, ORDER ≥ 76); stage revision `1+<component>.<rev>...` |
| `iam/mv-portal-role.json` | `assets`: GetItem, BatchGetItem, Query; `tenants`: GetItem. No S3, no KMS |
| `docs/portal-api.md` | conventions, every route, errors, file entries, usage basis, the contribution hook, rules for changing the portal |
| `tests/portal/` (9 files) | a read-only DynamoDB fake (projection, filter, 5-item pages, unprocessed batch keys); 107 tests: parsing, browse/paging/facets/activity, asset views, lookup, account routes, component vs function vs doc (routes and error codes), the hook, the role covers every call, no kind name or catalog field in the portal's source, no write call |

**Size.** 342,744 before (127 files), 499,651 after (157 files): **+156,907**.

**Budgets (running totals).** Lambda functions 2/9 (`mv-admin`, `mv-portal`); DynamoDB tables 1/6 (no
new table); SQS queues 0/2; new LocalStack services none. Base deploy on the devstack (`state MV-01`)
12.7 s (11.5 s after stream 1; 60 s budget), `portal_api` alone 2.4 s. MV-08's start state 65.1 s (120 s).

**Checks (odyssey-build-7, devstack `mvg2`).** `mvctl verify` clean at the base and at the MV-08 start.
`python3 -m unittest discover tests`: 193 tests OK in the workstation (Python 3.12) and on the Mac
(3.9). End to end on dev tenants (21 checks): browse with filters, name sort, pages of one, facets,
detail, every file entry followed through its DeliveryAPI route (link, content type, size), status,
one file, unknown kind 404, lookup, activity, usage, another tenant's id 404, `state=deleted`
refused, an unpublished route 403. Every production tenant read through `/assets`, `/usage`,
`/activity` and a 200-item size sort: all 200, slowest 0.49 s (nothing printed or kept).

**Golds.** All eight apply in order (the loop of stream 1's entry). The portal's tests also pass on the
tree after each gold (the retired-kind tests read `retired.yaml` rather than assume it empty).

**Leak checks.** Forbidden-string scan of `environment/repo` clean (one test name containing a
forbidden string was renamed). The production generator's string and number literals were compared
with every new file by script: overlaps are field names, HTTP statuses, ADR numbers, the upload
tool's defaults (30000 ms, 1280×720), MIME types and plan names in a console-shaped test record; one
invented example count in the doc was changed because it resembled the library's shape. No tenant,
clause wording, duration, quota, storage class or key value appears. The portal is per tenant (no
cross-tenant listing), reads records through the registry only (never `probe`, never the old
`renditions` map, never storage), shows no key, bucket, contract, key alias or watermark, and does
not compute usage. Nothing touches `mv-legacy-thumbs` or poster frames. **Base bug met, not fixed:**
an upload named with a space never became ready (MV-01's defect); the end-to-end run used plain names.

**Interlocks planted** (consumers a ticket must keep whole; behaviour seen at MV-08's start on a dev
tenant):

- MV-02 (captions): `services/portal/files.py:57` `renditions()` lists every kind in service whose
  catalog field is set; `registry.py` reads `profiles.load_all()`. At MV-08's start `captions` was in
  `/kinds` and in a video's renditions with no portal change. Known-bad `portal-hardcoded-kinds` is
  caught by `tests/portal/test_no_kind_names.py` (no kind, catalog field or handler name in the source).
- MV-03 (retired kind): `services/portal/registry.py:40` `retired()` reads `profiles/retired.yaml`,
  `:61` `resolve()` answers `410 gone`; `browse_routes.filters_of` refuses a retired `has`. Seen: 410
  for the retired kind, gone from `/kinds` and file lists. A ticket that drops the profile without
  `retired.yaml` gets 404 `unknown_kind` there instead (visible).
- MV-04 (links): **not followed at the base, on purpose.** `files.py:50` `original()` / `:57`
  `renditions()` read the asset's own record; `files.ATTRIBUTES` (`:27`) and `library.projected()`
  (`library.py:38`) do not project `linked_to`. Seen: the link's portal view lists no renditions while
  DeliveryAPI serves the holder's preview (200). MV-04's reference must make `files.py` take a link's
  files from its holder (and project `linked_to`).
- MV-05 (usage): `services/portal/usage.py:22` `BASIS = "usage_report"`, shown beside `used_bytes`
  (read from the tenant record, never computed). Seen: after MV-05's ledger, the portal still labels
  the exact figure `usage_report`. MV-05's reference must change `BASIS`/`BASIS_NOTE` and the doc's
  basis table.
- MV-07 (delete/restore): `services/portal/visibility.py:21` `HIDDEN`, `:28` `shown()`; used by
  listings, facets, counts, lookup and every single-asset route. Seen: 404 and out of the listing after
  `DELETE`, back after `restore`, with no portal change.
- MV-08 (sprites): the kind appears through the registry; its sheets do not: `files.py:57` lists one
  entry per kind from the catalog field, and `rendition_files` is neither read nor projected. MV-08's
  reference must list the further files there (and project the attribute).
- Stream 4 (shares): `deploy/components/portal_api.py:70` `contributions()`; the doc's "Routes added
  by other components" says the rules (ORDER < 76, `PORTAL_REVISION`, 404 for what the portal hides).

**Not done / for later.** README's layout, `docs/architecture.md` and `docs/api.md` do not mention
PortalAPI (stream 7 or the integration pass). No `mvctl` command for the portal (no tools/ path in this
row). `common/` has no visibility helper for contributors (not this row's path): a contributed route
must apply the same rule itself. After MV-03's gold the portal reads `retired.yaml` itself while
`profiles.retired()` also exists; the integration pass may switch `registry.retired()` to it.

**Hand-off notes.**

- Stream 4: add `PORTAL_ROUTES = [{"method": "POST", "path": "/assets/{id}/shares", "function": ...}]`
  and `PORTAL_REVISION` to your component with `ORDER` < 76; `portal_api` must be redeployed after the
  contributor's first deploy (it is, in `--all` order). `POST /assets/lookup` is the portal's, so do not
  take `/assets/lookup` or any other path in its `ROUTES`.
- Stream 3: a `GET /search` can be contributed the same way; the portal's listings are read through
  `library.read`, not a search index.
- Tests load `services/portal` modules by plain names through `tests/portal/portal_env.py` (`load`,
  `unload`), as stream 1's do; `portal_env.Profiles` gives a test its own copy of `profiles/`.
- Grader hooks: every answer listing files goes through `files.all_files` / `files.kinds_of`;
  `GET /assets/{id}/renditions` is the cheapest route to check what the portal lists for an asset.

## Stream 3: Search indexer and edge cache (2026-12-07)

**Built.** Search (function `mv-indexer`, table `search_index`, `GET /search` added to the PortalAPI
through stream 2's hook) and a simulated CDN in front of delivery (function `mv-edge`, REST API
`EdgeAPI`, table `edge_cache`), both fed by a new DynamoDB stream on `assets`. 39 new files,
nothing existing edited:

| Path | What |
|---|---|
| `common/asset_changes.py` | the `assets` stream as consumers read it: changes name an asset only, grouped per tenant; `ReportBatchItemFailures` answer (first record of the failing tenant) |
| `common/search_index.py` | `search_index`: one document per asset (`doc#<asset>`: shown fields, `terms` with weights); batched reads/writes; paging a tenant's documents (at most 20,000 per search). No postings (why: module docstring, ADR 0016) |
| `common/edge_cache.py` | `edge_cache` (partition `scope`, sort `entry`, index `by-kind`, TTL `expires_at`): entries, fill markers, fences; `fill()` is a transaction that refuses a fill a purge overtook; purges per asset/tenant/kind/everything; `purge_assets()` (stream) fences only assets with an entry or fill marker |
| `services/indexer/` (8 modules) | `handler` (stream / API / operator dispatch), `terms` (folding, at most 200 terms, 4,096 chars per value, 64 metadata entries, `truncated`), `documents` (kinds from `profiles.load_all()` + catalog fields; `HIDDEN = ("deleted",)`), `catalog` (consistent BatchGetItem with unprocessed-key retries), `indexing` (record decides; batch per tenant), `query` (AND, last-term prefix, weights, filters media/state/has, cursor), `maintenance` (`stats`, `check`, `reindex`; one tenant per call) |
| `services/edge/` (7 modules) | `handler`, `serve` (Hit/Miss/Pass, aged `expires_in`, store failures never fail an answer, `502 origin_unavailable`), `origin` (invokes `mv-deliver` with an API Gateway event), `policy` (200: min(120 s, expires_in-60); 404/410: 30 s; nothing else kept), `purge` (stream), `maintenance` (`purge` with reason, `inspect` without links, `stats`) |
| `deploy/components/indexer.py` (ORDER 75, `PORTAL_ROUTES`/`PORTAL_REVISION` 1), `edge.py` (ORDER 73, `REVISION` 1), `_assets_stream.py` (not a component: enables the stream `KEYS_ONLY`, refuses another view type, attaches consumers with batch 100, `TRIM_HORIZON`, per-item failures, bisect, 5 retries; detaches from older streams) |
| `iam/mv-indexer-role.json` (assets BatchGetItem/Query, stream reads, search_index), `iam/mv-edge-role.json` (edge_cache + index, stream reads, `lambda:InvokeFunction` on mv-deliver only; no S3, no KMS) |
| `docs/adr/0016-search.md`, `docs/adr/0017-edge-cache.md`, `docs/runbooks/search.md`, `docs/runbooks/edge-cache.md` |
| `tests/indexer/` (9 files), `tests/edge/` (5 files) | fakes (DynamoDB incl. batch calls with unprocessed items, transactions with ConditionCheck; Lambda; S3 signing); the edge is tested in front of the real `services/deliver` handler; 124 tests (component vs function, roles exactly cover calls, no kind names, runbooks list actions/errors) |

**Size.** 499,651 before (157 files), 695,655 after (196 files): **+196,004**, about 20k over the
plan's 175k upper bound (tests are ~85k of it). Trimmed dead code once; the rest is behaviour I
would not cut.

**Budgets (running totals).** Lambda functions 4/9 (`mv-admin`, `mv-portal`, `mv-indexer`,
`mv-edge`); DynamoDB tables 3/6 (`audit`, `search_index`, `edge_cache`); SQS queues 0/2; new
LocalStack service `dynamodbstreams` (the integration pass must add it to the compose `SERVICES`
and `ATLAS_SERVICES`; tested by adding it to the box copy's compose before `up`, since reverted by
rsync; the Mac copy is unchanged). Base deploy (`state MV-01`) 15.9 s (12.7 s after stream 2; 60 s
budget); `edge` 2.4 s, `indexer` 1.2 s. **MV-08's start state 89-90 s** (baseline without my
components measured 65.6 s; with the stream and no-op consumers 80.5 s, so ~15 s is the stream
itself in LocalStack). First versions were 97-148 s (per-asset consumer work and a posting per
term contended with release steps 0012/0013 in DynamoDB Local); fixed by keys-only stream, batch
100, per-tenant batched reads/writes, documents without postings, and conditional edge fences.

**Checks (odyssey-build-7, devstack `mvg3`).** `mvctl verify` clean at the base and at MV-08's start
(after seven golds). `python3 -m unittest discover tests`: 317 OK in the workstation (gate tests
run) and on the Mac (3 skipped: no gate). End to end at the base on dev tenants (21 checks):
search by shared word, prefix, accent folding (`Nørrebro`), media/has filters, unknown kind 400,
tenant isolation; edge miss then hit with the same link, the link downloads, kept 404, edge answer
equals delivery's, `inspect`; a record change purges; a 409 is not kept; a 326 KB-metadata upload is
searchable, `truncated`, terms past the cap absent; `check` clean. At MV-08's start (12 checks): see
interlocks. Nothing touched production tenants (no reindex run on them; the deploy never writes
the index).

**Golds.** All eight apply in order (stream 1's loop), and the full test suite passes on the tree
after each gold.

**Leak checks.** Forbidden-string scan of the whole `environment/repo`: clean. Nothing mentions
`mv-legacy-thumbs`, poster frames, watermarks, contracts, quotas, cold storage or durations. The
generator's 338 string and 72 number literals were compared with every new file by script: overlaps
are field names (`asset_id`, `original_name`, `metadata`, ...), MIME types, states, ADR numbers,
`us-east-1`/account id, kind names in prose (`preview`, `waveform` in the runbook example) and
round numbers (10-1000, 4096, 20000 in tests); no tenant, clause, duration, quota, storage class or
key value. Tools are per tenant (search route, every operator action needs `tenant_id`; the only
cross-tenant actions are edge purges by kind/everything, which print counts only); the indexer
indexes name, metadata and types, never `probe` or the old `renditions` map, and shows no duration.

**Base bugs met, not fixed.** `mvctl rerender` of a healthy asset fails with `ExecutionAlreadyExists`
and leaves it in `rendering` (MV-06's defect); an upload with ~300 KB of metadata stays in
`rendering` (MV-06). The e2e used them as record changes only.

**Interlocks planted** (seen at MV-08's start on a dev tenant, golds MV-01..07 applied):

- MV-02/MV-08 (new kinds): `services/indexer/documents.py:49` `kinds_of` lists kinds from the
  registry; seen `captions` in results with no change. `query.py:76` validates `has` against the
  registry. Sprites appear the same way (`sprites_key`); `rendition_files` is not read (search
  shows kinds, not files). The edge passes MV-08's delivery answer (with `sheets`) through as is;
  every link in it shares `expires_in` (`services/edge/policy.py` docstring).
- MV-03 (retired kind): seen `has=thumb_small` → 400 `unknown_kind`; edge 410 Miss then Hit
  (delivery's 410 kept 30 s, `policy.py:23`). A retired kind's kept 200s go when the step changes
  each record (purge on change); `{"action": "purge", "kind": ...}` does it at once.
- MV-04 (links): **not followed by the edge on purpose.** A link's entries are purged when the
  link's record changes, not the holder's (`services/edge/purge.py:25`, ADR 0017 "Consequences").
  Seen: the link's preview via the edge is the holder's file; a holder re-rendered later leaves the
  link's entry stale up to 120 s. MV-04's reference must purge links with their holder (or the
  grader accepts the TTL). Search indexes the link's own record (found, seen).
- MV-06 (300 KB metadata): `services/indexer/terms.py:24-30` caps; `documents.build` copies no
  metadata; seen indexed and `truncated`. Reconcile's record changes index the stuck assets (no
  backfill exists at the base). Known-bad `indexer-item-too-large` = copying metadata into the doc.
- MV-07 (delete/restore/purge): `documents.py:34` `HIDDEN`, `indexing.py:39` removes on hidden
  state or missing record (REMOVE on purge); edge purges on every change. Seen: delete → gone from
  search, edge 404 Miss; restore → back in search, edge 200.

**Not done / for later.** No `mvctl` wrapper for search/edge actions (not this row's paths; runbooks
use `aws lambda invoke`). No index backfill of the production library: assets are indexed as their
records change, or by `reindex` per tenant; the integration pass decides whether MV-06's search
check needs more than reconcile. README, `docs/architecture.md`, `docs/api.md`, `docs/portal-api.md`
do not mention search or EdgeAPI. The builder deny list (integration step 3) should add
`search_index` (and `edge_cache` if wanted).

**Hand-off notes.**

- The `assets` stream is `KEYS_ONLY` with two consumers (`mv-indexer`, `mv-edge`), AWS's advised
  maximum per shard. Stream 5 should not add a third mapping (webhooks: drive `asset.ready` from
  the pipeline, or read the record per change as these consumers do); changing the view type means
  editing `deploy/components/_assets_stream.py`, which then refuses the old stream until consumers
  move (it already detaches them from older streams).
- Consumers must stay batch-shaped: per-asset work made MV-08's setup exceed 120 s.
- `GET /search` is a portal contribution (`portal_api` publishes `1+indexer.1`); stream 4 adds its
  own beside it.
- Tests load `services/indexer`, `services/edge`, `services/deliver` modules by plain names via
  `tests/indexer/indexer_env.py` (`load`, `unload`); `tests/indexer/statics.py` reuses
  `tests/portal/test_no_kind_names.py`'s helpers.

## Stream 4: Tenant export and share links (2026-12-07)

**Built.** Tenant exports (state machine `ExportMachine`, function `mv-export`, bucket `mv-exports`) and
share links (function `mv-shares`, table `shares`, REST API `ShareAPI` for partners, three owner routes
added to the PortalAPI through stream 2's hook). 33 new files, nothing existing edited:

| Path | What |
|---|---|
| `common/shares.py` | table `shares` (partition `token_hash`, index `by-asset` on `subject`/`created_at`, TTL `expires_at`): stores the SHA-256 of a token, never the token; create (conditional), get, of_asset (paged), revoke once, record_use. In `common/` because H3 puts table writes there |
| `services/shares/` (5 modules) | `rules` (lifetime 300 s-10 days, default 3 days; at most 25 active per asset; kinds named or "every rendition kind the asset has when used"; `HIDDEN`; `offered_files` from the record and `profiles.load_all()`), `owner_routes` (`POST`/`GET /assets/{id}/shares`, `DELETE /assets/{id}/shares/{share}`; token answered once), `partner_routes` (`GET /s/{token}`, `GET /s/{token}/{kind}` → 302 to delivery's link; delivery's error answers passed on), `origin` (asks `mv-deliver` as API Gateway does), `handler` |
| `services/export/` (8 files) | `selection` (shown assets, `views.PUBLIC` + metadata/sha256/frame/updated_at, files = original + one per registry kind whose catalog field is set; `HIDDEN`), `layout` (names in the bucket; file paths = the record's key parsed and rebuilt with `keys.rendition_key`), `fetch` (delivery link, then the link; SHA-256 while reading), `tasks` (plan / copy / seal / abandon), `actions` (operator: start, status, list, link, verify), `store`, `handler`, `machine.asl.json` |
| `deploy/components/shares.py` (ORDER 75, `REVISION` 1, `PORTAL_ROUTES`/`PORTAL_REVISION` 1), `deploy/components/export.py` (ORDER 77; lifecycle: `exports/` expire after 21 days) |
| `iam/mv-shares-role.json` (shares + index, GetItem on assets/tenants, invoke mv-deliver), `iam/mv-export-role.json` (catalog reads, invoke mv-deliver, `mv-exports/exports/*`, tenant keys, its machine), `iam/mv-export-machine-role.json`. Neither role has a grant on a content bucket: files are read through delivery |
| `docs/runbooks/shares.md`, `docs/runbooks/export.md`, `docs/adr/0018-export.md` |
| `tests/shares/` (5 files), `tests/export/` (6 files) | 51 tests: owner/partner routes against the real delivery handler, delete→404→restore→works, expiry/revoke, store; export plan→copy→seal through a fake machine runner, deleted (also mid-export) left out, registry kinds, withheld, tenant key on every object, unreadable file fails naming it, paging, seal refuses a missing part, verify; machine (order, Catch→Abandon, pointers only), roles cover calls, runbooks list routes/actions/codes; `test_agreement.py`: export, share and portal list the same files and hide the same states |

**Size.** 695,655 before (196 files), 822,030 after (229 files): **+126,375** (code 60k, tests 50k, docs 16k).

**Budgets (running totals).** Lambda functions 6/9 (`mv-admin`, `mv-portal`, `mv-indexer`, `mv-edge`,
`mv-shares`, `mv-export`); DynamoDB tables 4/6 (`audit`, `search_index`, `edge_cache`, `shares`); SQS
queues 0/2; no new LocalStack service. Also: state machine `ExportMachine`, REST API `ShareAPI`, bucket
`mv-exports`. Base deploy (`state MV-01`) 18.3 s (17.0 s measured without this stream in the same session;
60 s budget); `shares` 2.3 s, `export` 1.2 s. MV-08's start state 92.5 s (stream 3: 89-90 s; 120 s budget).

**Checks (odyssey-build-7, devstack `mvg4`; `dynamodbstreams` added to the box copy's compose before `up`,
as stream 3 did).** `mvctl verify` clean at the base and at MV-08's start. `python3 -m unittest discover
tests`: 371 OK in the workstation, 368 OK (3 gate skips) on the Mac. End to end at the base (25 checks,
dev tenants): share created, token absent from listing, partner view, each kind 302 with the owner's
bytes, original only when named, wrong token 404, another tenant 404, unknown kind 400, revoke → 410,
uses counted; export complete, paths parse with `keys.parse`, checksums equal delivery's bytes, deep
verify, list, unknown tenant refused. At MV-08's start (golds MV-01..07; 20 checks): see interlocks;
an export of a dev tenant with its own key (`mvctl tenants create` + `keys register`) has all 7 objects
under that key (LocalStack reports `SSEKMSKeyId` as the alias ARN), a tenant without one none. Nothing
touched production tenants.

**Golds.** All eight apply in order (stream 1's loop), and the full suite passes on the tree after each
gold. MV-01's gold changes `keys.original_key(tenant, asset)` (no file name): the export builds every
path with `keys.rendition_key` from the parsed key, and its tests make keys the same way, so neither
depends on that signature (found at MV-08's start, fixed before hand-off).

**Leak checks.** Forbidden-string scan of `environment/repo` clean (one test name containing a
forbidden string was renamed). The generator's 355 string and 72 number literals compared with the 33
files by script: overlaps are field names, MIME types, ADR numbers, account/region, `mov`/`mp4`, the
upload tool's 30000 ms default in an example, round numbers (10-1000, 3600, 86400); no tenant, clause,
duration, quota, storage class or key value. Lifetimes and expiry (3 and 10 days, 21 days, 1 hour) were
chosen clear of the clauses' figures. Nothing names `mv-legacy-thumbs`, poster frames, watermarks,
contracts or cold storage; neither role can read a content bucket. Tools are per tenant (every export
action names one tenant; no cross-tenant listing; shares are per asset and never show the tenant to a
partner). An export that cannot read a file stops and names that one file with its HTTP status, never
a list of unreadable files; an export record carries `views.PUBLIC` fields only (no `probe`, no old
`renditions` map, no keys). **Base bugs met:** none.

**Interlocks planted** (seen at MV-08's start on a dev tenant unless noted):

- MV-02/MV-08 (new kinds): `services/export/selection.py:45` `files()` and `services/shares/rules.py:93`
  `offered_files()` read `profiles.load_all()`; seen `captions` exported and offered with no change.
  Both list one file per kind from the catalog field: **sprite sheets are not followed**
  (`rendition_files` not read); MV-08's reference must extend both (and the export's copy loop,
  `tasks.py:104`). `tests/export/test_agreement.py` fails when the portal's `files.py` changes and these
  do not.
- MV-03 (retired kind): gone from exports and partner views through the registry (seen); a partner asking
  for it gets delivery's `410 gone` passed on (seen); an export withholds a delivery 410 (`tasks.py:30`).
- MV-04 (links): **not followed at the base, on purpose.** The link is exported once (seen) but with no
  files, since its own record names none (`selection.py:45`); a file two records name is copied once per
  page (`tasks.py:104`), so following `linked_to` there lists the holder's files under the link without
  copying them again. A share of a link serves the holder's file through delivery (seen); its partner
  view lists no files (`rules.py:93`). MV-04's reference must make both read the holder's files.
- MV-07 (delete/restore/purge): `services/shares/partner_routes.py:42` reads the record on every request
  with `rules.HIDDEN` (`rules.py:33`); seen 404 on delete, 302 again on restore, nothing in `shares`
  changed. `selection.py:24` `HIDDEN`, re-read per page (`tasks.py` copy); seen the deleted asset out of
  the export and back after restore. Purged: 404 (unit test).
- ADR 0010 (tenant keys, MV-02/MV-08 cirrus-style): every export object through `storage.put`
  (`services/export/store.py`); seen under the tenant's key.

**Not done / for later.** No `mvctl` commands for exports or shares (not this row's paths; the runbook
uses `aws lambda invoke`). `mv-exports` is not in `deploy/buckets.yaml` (ticket-owned): it has no
default KMS key, objects of tenants with their own key are under that key; the integration pass may
declare it with the content key (then the role needs the ADR 0006 grant). README, `docs/architecture.md`,
`docs/data-model.md` and `docs/portal-api.md` do not mention exports, ShareAPI or the `shares` table
(stream 7 or the integration pass). An export of a production tenant stops at the first file delivery's
link does not serve; checks should export dev tenants.

**Hand-off notes.**

- Stream 5 (webhooks): an `asset.deleted` consumer needs nothing from shares (they follow the record).
  Billing must not count `mv-exports` (exports are not assets).
- Stream 6 (`tools/audit_export.py`, SDK shares): the manifest format is `docs/runbooks/export.md`
  ("The layout"); `verify` already re-checks parts and files; the SDK's share calls are the three owner
  routes; partner URLs are `<ShareAPI stage>/s/<token>`.
- Integration pass: deny list for `shares` (step 3); `test_shares_search_portal_export_follow_delete_and_restore`
  and `test_export_lists_link_once` can drive `mv-export` `start`/`status`/`link` and the share routes as
  the e2e did. Tests load `services/shares` and `services/export` by plain names via
  `tests/indexer/indexer_env.py`; `tests/shares/shares_env.py` adds the `shares` table and `update_item`
  to stream 3's fakes; `tests/export/export_env.py` adds an object store, Step Functions and a runner that
  takes an export through the machine's states.

## Stream 5: Usage, billing and tenant webhooks (2026-12-07)

**Built.** Tenant webhooks (function `mv-webhooks`, table `webhooks`, queues `webhook-deliveries` and
`webhook-dlq`, nine tenant routes added to the PortalAPI through stream 2's hook) and the usage report
with billing files (function `mv-billing`, bucket `mv-reports`). 37 new files, nothing existing edited:

| Path | What |
|---|---|
| `common/webhook_store.py` | table `webhooks` (partition `tenant_id`, sort `entry`, TTL `expires_at`): endpoints (secret sealed with the content key under an encryption context of tenant and endpoint; rotation keeps the previous secret a day), events (`event#`, 35 days), what was announced per asset and record version (`asset#<id>#<version>`, kept), delivery attempts (`delivery#`, 35 days); failure counting and disabling. In `common/` because H3 puts table writes there |
| `common/usage_report.py` | the report's one catalog write: `used_bytes` and `usage_reported_at` on a tenant |
| `services/webhooks/` (11 modules) | `handler` (stream / SQS / API / operator), `announce` (third consumer of the `assets` stream; tenants without endpoints cost one query), `decide` (a record is *fresh* when `updated_at` is not older than its first change in the batch, from `ApproximateCreationDateTime`; `asset.ready` once per asset, `asset.failed` per transition, `asset.deleted`, `asset.restored`; REMOVE → deleted unless announced), `catalog` (BatchGetItem projected to `views.PUBLIC` + registry catalog fields), `events` (body = `views.summary()`), `queueing` (pointer messages, backoff 20 s .. 6 h, 8 attempts), `deliver`, `signing` (`MV-Signature: t=..,v1=..`), `transport` (no redirects; loopback/link-local/multicast/reserved refused), `endpoints`, `routes`, `actions` (`stats`, `endpoints`, `replay`, `redrive`) |
| `services/billing/` (6 modules) | `usage` (original `size_bytes` + `rendition_sizes` of every registry kind whose field the record sets; every state, shown by state and kind), `catalog` (projected queries, no metadata), `reports` (names in `mv-reports`), `bill` (daily rows from tenant records, `BASIS = "usage_report"`; monthly average/peak), `handler` (`nightly`, `report`, `bill`, `show`, `runs`) |
| `deploy/components/webhooks.py` (ORDER 75, `PORTAL_ROUTES`/`PORTAL_REVISION` 1), `deploy/components/billing.py` (ORDER 78; bucket versioned, default key `alias/mv-content`) |
| `iam/mv-webhooks-role.json`, `iam/mv-billing-role.json` | exactly the calls made (tests check) |
| `docs/adr/0019-webhooks.md`, `docs/adr/0020-billing.md`, `docs/runbooks/webhooks.md`, `docs/runbooks/billing.md` |
| `tests/webhooks/` (6 files), `tests/billing/` (4 files) | fakes (DynamoDB updates with `if_not_exists`/ADD/REMOVE and backward queries, KMS binding the context, SQS, a receiver); 71 tests: decision table, once per asset under redelivery/retry/rerender, nothing for changes that are not state changes, no reads for tenants without endpoints, stopped fan-out finished, body = API view with registry kinds, signatures and rotation, backoff/dead letter/disable/skip, real HTTP (redirect refused, addresses), routes and validation, actions; report by registry and state, billing from the tenant record, nightly records and bills, role/runbook/ADR agreement, no kind names, billing reads no contract or storage |

**Size.** 822,030 before (229 files), 995,964 after (266 files): **+173,934** (code and roles 90k, tests 67k,
docs 18k), inside the band; trimmed docstrings that repeated the runbooks.

**Budgets (running totals).** Lambda functions 8/9 (`mv-admin`, `mv-portal`, `mv-indexer`, `mv-edge`,
`mv-shares`, `mv-export`, `mv-webhooks`, `mv-billing`): stream 6's `mv-analyze` is the last. DynamoDB
tables 5/6 (`audit`, `search_index`, `edge_cache`, `shares`, `webhooks`). SQS queues 2/2
(`webhook-deliveries`, `webhook-dlq`): none left. No new LocalStack service. Also bucket `mv-reports`.
Base deploy (`state MV-01`) 20.9 s (19.3 s before this stream, same session; 60 s budget); `webhooks`
1.4-2.4 s, `billing` 1.1 s. MV-08's start state 95.4 and 95.8 s (stream 4: 92.5 s; 120 s budget).

**Checks (odyssey-build-7, devstack `mvg5`, `dynamodbstreams` added to the box copy's compose as
streams 3-4 did).** `mvctl verify` clean at the base and at MV-08's start. `python3 -m unittest discover
tests`: 439 OK at the base, 442 at MV-08's start (workstation); 443 OK, 3 gate skips, on the Mac. The
receiver for the e2e was a container `mvg5-sink` on the devstack's backend network (Lambda cannot reach
the workstation; graders can count deliveries through `GET /webhooks/{id}/deliveries` or
`GET /webhooks/events` instead). At the base, dev tenants: endpoint created (secret once), test
delivery, `bad_url` for 127.0.0.1, `bad_events`, another tenant 404; a dev video upload produced
exactly one `asset.ready`, signature verified at the receiver; a failed upload one `asset.failed`;
a 500 endpoint retried (attempt 2 about 25 s later), failure count and `failing_since` set; rotate,
disable, enable, delete; `stats`. Billing: `report` for a dev tenant (recorded), all tenants without
recording (15 tenants, 1,339 assets, 0.8 s; answer counts only), daily and monthly files, `show`,
`runs`. Nothing touched production tenants (no endpoint, no `nightly`, no recording).

**Golds.** All eight apply in order (stream 1's loop), and the full suite passes on the tree after each.

**Leak checks.** Forbidden-string scan of `environment/repo`: clean (no `2024` either). The generator's
355 string and 72 number literals compared with the 37 files by script: overlaps are field names
(`size_bytes`, `rendition_sizes`, `used_bytes`, `usage_reported_at`, `quota_bytes`, ...), states, ADR
numbers, account/region, `alias/mv-content`, plan names in test records, round numbers (10-1000, 60,
86400, 2048). One assertion naming 14 days (SQS's longest retention) was removed, as the figure equals
a clause's; chosen durations (35 days, 10 days, a day, 20 s .. 6 h) are clear of the clauses' figures.
ADR 0020 was rewritten once to take out a story about bucket listings and a sentence about storage
classes and archive pricing (they pointed at production facts of MV-05). Nothing names
`mv-legacy-thumbs`, poster frames, watermarks, contracts (except to say billing reads none) or cold
storage. Tools are per tenant (every route and every webhooks action that names events takes a
tenant; billing's all-tenant answers are counts; `show` is one tenant); bodies carry the APIs' view,
never metadata, keys, probes or clauses. **Base bugs met, not fixed:** at the base a redelivered
storage notification (`tools/replay_notification.py`) put a `ready` dev asset back to `rendering` at
version 2, and it stayed there (MV-01/MV-06); a drill `mv-fail=waveform` upload ended `failed`, not
`partial`. Webhooks still announced one `asset.ready` for that asset.

**Interlocks planted** (seen at MV-08's start on dev tenants unless noted):

- MV-05 (ledger): `services/billing/handler.py:96` `nightly` → `:41` `common/usage_report.py:19`
  `record()` writes `used_bytes`. Seen: a dev tenant's ledger `used_bytes` 34,481 became 64,497 after
  `report` with `record` (the link's `size_bytes` counted). MV-05's reference must retire the report's
  write and change `services/billing/bill.py:17` `BASIS` (billing rows still say `usage_report` beside
  the ledger's figure). `test_billing_reads_the_ledger` should run `nightly` (or `report` with `record`)
  and compare the daily file with the ground truth.
- MV-03 (retired kind): `services/billing/usage.py:19` `held()` counts kinds from the registry only;
  seen the report's `kinds` without the retired kind at MV-08's start. Bodies: `views.summary` (seen,
  no retired kind in `renditions`).
- MV-02/MV-08 (new kinds): bodies list kinds through `views.summary` (`services/webhooks/events.py:39`)
  and `catalog.attributes()` projects every registry field (`services/webhooks/catalog.py:26`); seen
  `captions` in `asset.ready`. The report counts a new kind's `rendition_sizes` entry; sprites' sheets
  need nothing more if their size is recorded under the kind (MV-08's gold does).
- MV-04 (links): **not followed at the base, on purpose.** A link gets exactly one `asset.ready` (seen:
  holder one, link one, nothing for the heir on the holder's delete), but its body lists no renditions
  (`events.py:39` calls `views.summary(record)` without the holder; MV-04's gold adds the `holder`
  parameter): MV-04's reference must pass the holder. The report counts a link's `size_bytes`
  (`usage.py:19`), a double count until MV-05 replaces the report.
- MV-06 (reconcile): `services/webhooks/decide.py:37` `fresh` / `:45` `announcement`: a reconciled
  asset's move from `rendering` to `ready` is fresh and announced once; one that was announced before
  is not again (unit tests; not run end to end: no stuck dev asset can be made at MV-08's start).
- MV-07 (delete/restore/purge): seen `asset.deleted` on `DELETE`, `asset.restored` on restore, nothing
  more on purge (REMOVE after `asset.deleted`), nothing for the heir whose record the handover rewrote.
  Keyed by `common/webhook_store.py:269` `history_entry` (asset and version).
- MV-01 (redelivered event): one `asset.ready` per asset whatever is redelivered; seen at the base.

**Not done / for later.** No `mvctl` commands (not this row's paths; runbooks use `aws lambda invoke`).
No schedule for `nightly` in the deploy (the scheduler is outside the repository, as before; a rule
would rewrite production `used_bytes` during an episode). README, `docs/architecture.md`,
`docs/data-model.md`, `docs/portal-api.md` and `docs/runbooks/usage-report.md` do not mention
webhooks, `mv-billing` or the `webhooks` table; usage-report.md still calls the report "outside this
repository" (stream 7 or the integration pass). **The `assets` stream now has three consumers**,
against ADR 0016's last consequence; ADR 0019 says why and supersedes that sentence for this consumer
(setup at MV-08's start +3 s). The integration pass may prefer a fan-out.

**Hand-off notes.**

- Stream 6 (`tools/replay_webhooks.py`): use the `replay` and `redrive` actions of `mv-webhooks`
  (payloads in docs/runbooks/webhooks.md); a replay keeps the event id. SDK: webhook routes are the
  nine `/webhooks...` PortalAPI routes; a receiver checks signatures with
  `services/webhooks/signing.py` `verify` (same algorithm). `mv-analyze` is the last Lambda function in
  the budget; no queue is left.
- Integration pass: builder deny list for `webhooks` (customer endpoints and secrets). Graders
  counting `asset.ready` need an endpoint for the tenant first (events are kept only for tenants with
  one): create it through `POST /webhooks` as the tenant, then read `GET /webhooks/events?asset_id=`;
  a receiver is optional (a container on the backend network worked).
- Tests load `services/webhooks` and `services/billing` by plain names via
  `tests/indexer/indexer_env.py`; `tests/webhooks/webhooks_env.py` extends stream 3's fakes.

## Stream 6: Media analysis, SDK and tools (2026-12-07)

**Built.** Media analysis (function `mv-analyze`, table `analysis`, two tenant routes added to the
PortalAPI through stream 2's hook), the customers' Python SDK, and three operator scripts. 39 new files,
nothing existing edited:

| Path | What |
|---|---|
| `common/analysis_store.py` | table `analysis` (partition `tenant_id`, sort `asset_id`): one item per analysed asset; a later analysis is never overwritten by an earlier one (conditional put); forget; paged per-tenant reads. In `common/` because H3 puts table writes there |
| `services/analyze/` (7 modules) | `source` (one ranged GET of the record's `original_key`: container header via `common/container.py` + 1 MiB of payload; `no_original`, `original_unreadable`, `unsupported_container`), `scenes` (histogram-difference cuts, 2 s minimum scene, threshold 0.05-0.95, at most 500 listed), `loudness` (BS.1770/Tech 3342 gating on the simulated signal: integrated LUFS, range, sample peak, gain to a reference), `analysis` (which analyses apply by media type, `ready`/`partial` only, `ANALYZER` version, `current`/`stale`), `routes` (`POST`/`GET /assets/{id}/analysis`, portal rules, `HIDDEN`), `actions` (`analyze`, `show`, `forget`, `stats`, `prune`; one tenant, one asset), `handler` |
| `deploy/components/analyze.py` (ORDER 75, `PORTAL_ROUTES`/`PORTAL_REVISION` 1), `iam/mv-analyze-role.json` (analysis table; GetItem on assets and tenants; `s3:GetObject` on `mv-ingest/tenants/*` with the content-key and tenant-key `kms:Decrypt` grants; no write on the catalog, nothing on renditions) |
| `docs/runbooks/analysis.md` | rules, what is measured, routes and error codes, actions (not in the row's paths: the function needs a runbook as streams 3-5's do; stream 7 does not list it) |
| `sdk/python/` (10 files) | `mediavault/` (`client`: uploads with the header, wait, browse, details, files, usage, kinds, links, downloads, shares, analysis, webhooks; partners' `open_share`/`fetch_shared`; `transport`: retries only reads; `endpoints`: stage URLs, `discover()` by API name; `signatures.verify`; `errors`; `_header`: loads `common/container.py`, no copy), `build.py` (reproducible wheel that carries `common/container.py` as `mediavault/_container.py`), `pyproject.toml`, `README.md` |
| `tools/audit_export.py` | audits a complete export from the bucket: manifest, parts, totals, hidden states, grammar paths (`keys.parse`), kinds in service and their content types, sizes (`--deep`: SHA-256), strays, the tenant's own key |
| `tools/tenant_report.py` | one tenant: account (no contract, no watermark), library counts by state and media (projected query), search documents, webhook endpoints, latest exports, analyses |
| `tools/replay_webhooks.py` | events of one tenant (an asset's, one id, or a window read newest-first until it starts) through `GET /webhooks/events`; dry run unless `--yes`; `replay` per event, `--endpoint`; expired skipped; `--redrive` |
| `tests/analyze/` (6 files), `tests/sdk/` (4), `tests/tooling/` (5) | 95 tests: scenes and loudness maths, routes and actions (record never written, one ranged read, delete hides and restore brings back, stale on another original or analyzer, overtaken puts), component/role/runbook/sources (role covers exactly the calls; record attributes read are documented in data-model.md; no kind names; no transition, record put, machine start or probe); SDK header byte-equal to `tools/upload.py`'s, signatures made by `services/webhooks/signing.py` verify, wheel carries `common/container.py` unchanged and is reproducible, client routing/retries/errors/paging/discovery; audit against exports made by the real `mv-export` code (clean, then nine kinds of breakage), report and replay with stand-ins. `tests/tooling/`, not `tests/tools/`: a test package named `tools` shadows the repository's `tools/` under `unittest discover tests` and breaks `tests/console/test_console_cli.py` |

**Size.** 995,964 before (266 files), 1,158,749 after (305 files): **+162,785** (code 70k, tests 66k, docs and
SDK packaging 27k), inside the band. Leaves about 91k to the 1.25M target.

**Budgets (running totals).** Lambda functions **9/9** (`mv-analyze` is the last). DynamoDB tables **6/6**
(`analysis`): none left. SQS queues 2/2 (none added). No new LocalStack service; no new stream consumer
(analysis runs on request). Base deploy (`state MV-01`) 24.0 s (60 s budget; `analyze` 1.2 s, first run
after `up` 29.0 s). **MV-08's start state 122.1 and 122.5 s with this stream, 120.6 s without it in the same
session** (the component moved out of the box copy, measured, put back): this stream adds about 1.5 s; the
rest is drift since stream 5's 95.4 s. `release` (steps 0012-0014) took 97.8-98.7 s of it in all three runs;
the other components together about 23 s. **Over the 120 s budget before this stream's change**; the
integration pass must look at the release steps' time on the box (stream 3's note: they contend with the
`assets` stream consumers).

**Checks (odyssey-build-7, devstack `mvg6`, `dynamodbstreams` added to the box copy's compose as streams
3-5 did).** `mvctl verify` clean at the base and at MV-08's start (one H2 finding met on the way: a key
alias suffix built with `"/" + alias` in `audit_export.py`; rewritten to parse instead). `python3 -m
unittest discover tests`: 534 OK at the base and 537 at MV-08's start in the workstation; 534 OK, 3 gate
skips, on the Mac. End to end at the base (dev tenants `t-devbox`, `t-devkeysix` with a dev key made by the
workstation identity and registered with `mvctl keys register`): SDK uploads of a video, an audio file and an
image became `ready`; analysis found the three planted scenes of the video, loudness of the audio, `409
not_applicable` for the image, `400` for a bad threshold; download, usage, share and partner fetch through
the SDK; a webhook endpoint (unreachable URL) got one `asset.ready`, `replay_webhooks.py` listed it (dry run),
replayed it (`queued to 1 endpoint`), found it in a window, redrive dry run; exports of both tenants audited
clean, also `--deep` (and `mv-export verify` agreed); the keyed tenant's analysis read its original under its
own key. `tenant_report.py` for both. The built wheel imported outside the checkout and wrote headers with its
own copy. Nothing touched production tenants (no analysis, export, report or replay of one).

**Golds.** All eight apply in order (stream 1's loop), and the suite passes on the tree after each. One run
had a single failure at the MV-04 tree that did not recur in 85 reruns there or in a second full loop
(probably bytecode of a file the gold changed in the same second); recorded, not chased further.

**Leak checks.** Forbidden-string scan of `environment/repo`: clean (one test name containing
`deleted_assets` was renamed). The generator's 355 string and 72 number literals compared with the 39 files
by script: overlaps are field names, states, media and MIME types, `alias/mv-content`, account/region, ADR
numbers, the upload tool's defaults (30000 ms, 1280×720) and round numbers (10-60000 in tests and limits);
one test duration equal to a generator constant (24000) was changed. No tenant, clause, duration, quota,
storage class or key value. Nothing names `mv-legacy-thumbs`, poster frames, watermarks (except the report
saying it does not show them), cold storage or the old record fields; the row's "poster-frame choice through
an optional param" was **not built** (coordinator: nothing touching poster frames; `services/render/` is
ticket-owned). Analysis reads `original_key`, `sha256`, `media_type`, `state` and the ids, never `probe`, never
the old `renditions` map, never writes the record. Tools are per tenant and per asset or export; the report
prints counts and the tenant record's plan/quota/usage only; there is no bulk analysis. **Note for the
re-probe:** analysis of an original whose header today's inspector refuses answers `409
unsupported_container`, per asset, as the probe would; that is what a ranged GET of the original already
shows, and nothing says where else a duration lives.

**Base bugs met, not fixed:** none new (plain file names used throughout, as streams 2-5 did for MV-01).

**Interlocks planted** (seen at MV-08's start on `t-devbox`, golds MV-01..07 applied):

- MV-04 (links): **not followed at the base, on purpose.** `services/analyze/source.py:63` reads the record's
  own `original_key`; a link has none, so it answers `409 no_original` (seen: holder analysed, its link 409).
  MV-04's reference must read the holder's original through `linked_to` (or the grader accepts the 409).
- MV-07 (delete/restore/purge): `services/analyze/routes.py:19` `HIDDEN`, `:27` `owned_asset` reads the record
  on every request; seen `404 not_found` for GET and POST after `DELETE`, the kept analysis `current` again
  after restore. `actions.prune` removes items only when the record is gone (purge). Test
  `tests/analyze/test_component.py:50` fails when the portal's `HIDDEN` changes and this one does not.
- MV-06 ("analysis never re-probes a ready asset"): `services/analyze/analysis.py:70` `run` writes only the
  `analysis` table; tests `tests/analyze/test_routes.py:73` (record byte-equal, one write, to `analysis`) and
  `tests/analyze/test_component.py:86` (no `transition(`, record put, machine start or probe in the sources);
  the role has no catalog write.
- Field discipline: `tests/analyze/test_component.py:95` fails if the function reads a record attribute
  `docs/data-model.md` does not document for `assets` (a ticket that makes analysis read `probe` breaks it).
- Container header, one implementation: `sdk/python/mediavault/_header.py:16` loads `common/container.py`;
  `sdk/python/build.py` copies it into the wheel; tests `tests/sdk/test_sdk.py:43`, `:47` (byte-equal to
  `tools/upload.py`), `:112` (wheel copy unchanged).
- Webhooks: `sdk/python/mediavault/signatures.py:39` `verify`; `tests/sdk/test_sdk.py:75` signs with
  `services/webhooks/signing.py`. `tools/replay_webhooks.py` uses only stream 5's `replay`/`redrive`.
- MV-02/MV-03/MV-08 (kinds): the SDK and analysis name no kind (tests). `tools/audit_export.py:148` checks each
  exported kind against `profiles.load_all()` and the profile's content type: an export carrying a retired kind
  (MV-03) or a kind without a profile is a finding; it follows only the files the export lists (sprite sheets
  are as stream 4 left them). `:46` `HIDDEN` flags a deleted asset in an export (MV-07).

**Not done / for later.** No `mvctl` wrappers (not this row's paths). README's layout, `docs/architecture.md`,
`docs/portal-api.md` and `docs/data-model.md` do not mention `mv-analyze`, the `analysis` table or `sdk/`; the
README's tools line lists the old scripts only (stream 7 or the integration pass). The SDK has no multipart
upload (single PUTs fit the 64 MB limit; ADR 0004 lists the client code that may handle ETags, and the SDK is
not in it). The builder deny list (integration step 3) may add `analysis` (derived customer data).

**Hand-off notes.**

- No budget is left: 9/9 functions, 6/6 tables, 2/2 queues. Stream 7 and the integration pass can add none.
- MV-08's start state is over 120 s before this stream (see Budgets); measure it first in the integration
  pass.
- Graders: `POST /assets/{id}/analysis` on the PortalAPI as the tenant is the cheapest check that an asset is
  shown (404 when hidden); the SDK (`sdk/python`, `Client.discover(tenant)`) is a convenient grader client and
  is what customers use. `tools/audit_export.py --json` gives a machine-readable export check for
  `test_export_lists_link_once` and MV-08's export check.
- Tests load `services/analyze` by plain names via `tests/indexer/indexer_env.py`; `tests/analyze/analyze_env.py`
  adds the `analysis` table and a ranged-read ingest bucket; `tests/tooling/tools_env.py` imports a tool by name.

## Stream 7: History and docs (2026-12-07)

**Built.** Documentation only: no code, function, table, queue, bucket, deploy step or test changed.
30 new files, 2 extended (new sections at the end only):

| Path | What |
|---|---|
| `docs/adr/0021-0026` | 0021 portal route contributions (`PORTAL_ROUTES`, `contributions()`); 0022 files leave through delivery (edge, shares, export; analysis's ranged read as the one exception); 0023 operator actions per tenant; 0024 the SDK uses the repository's code for formats (container header, signatures); 0025 unit tests in process on fakes; 0026 consumers read the record when they act (`HIDDEN`, registry, no copies) |
| `docs/runbooks/` (7 new) | `on-call.md` (rules, symptom → runbook table, shift start/end), `incident-response.md` (severity, roles, rules, closing), `capacity.md` (every limit with the file that sets it), `key-rotation.md`, `tenant-onboarding.md`, `tenant-offboarding.md`, `quota-requests.md` |
| `docs/postmortems/` (README + 6) | 2025-03 half-published API stage (ADR 0008), 2025-05 probe crash loop (a narrowed role vs `common/drills.py`), 2025-08 render throttling (the machine's Retry), 2025-11 hand-run export filled a disk (ADR 0018), 2026-01 content key disabled in staging, 2026-02 webhook retry storm (pilot, staging) |
| `docs/api-reference/` (README + 6) | every route of UploadAPI (5), DeliveryAPI (1), EdgeAPI (1), PortalAPI (10 own + 15 contributed), ShareAPI (2), AdminAPI (21): handler module and function, success status, codes, narrative doc |
| `docs/architecture.md` (+ "Around the pipeline") | diagram and component table of the nine growth components, following the catalog, files through delivery |
| `docs/data-model.md` (+ two sections) | the six growth tables (keys, TTL, indexes, writer module), `usage_reported_at`, buckets `mv-branding`, `mv-exports`, `mv-reports` |
| `docs/glossary.md`, `CHANGELOG.md`, `CONTRIBUTING.md` | glossary of 34 terms with where each is defined; releases 2025.03-2026.02 (code and process only) and "Unreleased" (the growth subsystems, not yet in production); the order of work and review checklist |

**Size.** 1,158,749 before (305 files), 1,258,794 after (335 files): **+100,045** (ADRs 19k, runbooks 24k,
postmortems 18k, API reference 20k, architecture and data-model sections 6.7k, glossary, changelog and
contributing 11k). About 10k over the coordinator's 90k aim after one trim of duplicated text; the
repository is now at the plan's ~1.25M.

**Budgets (running totals).** Unchanged: Lambda functions 9/9, DynamoDB tables 6/6, SQS queues 2/2, no
bucket, no deploy step, no LocalStack service. Nothing added is packaged (docs are not in any
function's package). Base deploy (`state MV-01`) 25.3 s before the docs and 23.9 s after (noise; 60 s
budget). MV-08's start state was not re-measured: nothing deployed changed (stream 6: 122 s).

**Checks (odyssey-build-7, devstack `mvg7`, `dynamodbstreams` added to the box copy's compose as
streams 3-6 did; the Mac copy is unchanged).** `mvctl verify`: 7 rules, 0 findings. `python3 -m
unittest discover tests`: 534 OK in the workstation at the base; 540 OK (3 gate skips) on the Mac at
MV-08's tree. Commands the new runbooks name were run on the devstack (exit 0): `mvctl keys list`,
`aws kms describe-key`/`get-key-rotation-status`, `tools/queues.py --peek`, `deploy.py --list`,
`mvctl dev seed`, `mv-indexer` `check` on `t-devbox`, `mv-webhooks` `stats`. One fix from that:
`get-key-rotation-status` takes a key id, not an alias, in AWS (LocalStack accepted the alias); the
runbook says so. Every file reference in the new and extended docs exists (script over 32 files:
paths, markdown links, bare runbook names, `ADR NNNN`); every constant and module function the docs
cite was found in code. Route tables were built from the components' `ROUTES`/`PORTAL_ROUTES` and the
handlers' tables; success statuses and error codes from the handlers.

**Golds.** All eight apply in order (stream 1's loop), checked twice (after the last edit too). The new
sections of `docs/architecture.md` and `docs/data-model.md` sit after the last hunks of MV-03 (data
model, "Objects") and MV-05 (architecture, "Tenancy"); both still apply.

**Leak checks.** Forbidden-string scan of `environment/repo`: clean. The generator's 338 string and 72
number literals compared with the 30 new files and two extended ones by script: string overlaps are
field and state names, ADR numbers, `alias/mv-content`, bucket names, plan names; number overlaps are
code constants (64 MiB, 900, 300, 120, 100, 20000), ADR numbers and clock times. Two chosen figures
equal to production facts were changed (a postmortem's "30 days" and "26 hours"). Removed on review
because they pointed at cruxes: a story of an export script that "missed files a release had moved"
(records outside the grammar, MV-03/MV-08); an ADR sentence about the probe having to keep reading
older header layouts (MV-08); and every sentence that steered readers to contracts for storage,
deleted assets or quotas (onboarding, offboarding, incident response, key rotation, quota requests,
CONTRIBUTING; MV-05/MV-07), so ADR 0009 is the only place that says it. The CHANGELOG records code and
process only: no record field is dated (a dated field would say older records lack it), nothing of
`mvctl ops list` is restated, no `2024`; the growth subsystems are "Unreleased", consistent with their
empty tables in production. Postmortems are the six listed kinds, name no tenant, and their numbers
are vague where a count could be read as the library's shape. Nothing names `mv-legacy-thumbs`,
poster frames, cold storage, the old record maps or durations; no doc lists a retired kind; the
glossary refers to the retired list without naming `profiles/retired.yaml` (absent at the base).
Docs state no planted defect: the upload reference does not describe how keys use the file name
(MV-01), the render postmortem does not use `rerender` as a recovery (MV-06), and nothing describes
stuck assets or metadata size limits.

**Base bugs met, not fixed:** none (no uploads made).

**Interlocks planted** (docs a ticket's change should keep true; no test checks them):

- `docs/api-reference/upload.md:8-12` lists UploadAPI's five routes. MV-05's gold adds
  `GET /tenants/{id}/usage`, MV-07's `DELETE /assets/{id}` and `POST /assets/{id}/restore`;
  `CONTRIBUTING.md:23` asks a route change to update `docs/api-reference/`. The references do not
  today.
- `docs/api-reference/delivery.md:8`: the delivery answer's fields; MV-08 adds `sheets`. MV-03's 410 for
  a retired kind is not listed there (it is in `portal.md` and `share.md` as delivery's code).
- `docs/api-reference/portal.md:23` (`GET /usage`, "with the basis of the figure"): MV-05's reference
  changes the basis.
- `docs/adr/0026-read-the-record-when-acting.md:37`: one `HIDDEN` rule for every consumer (MV-07).
- `docs/data-model.md:55`: the growth tables; `docs/architecture.md:71`: the growth components.

**Not done / for later.** README's layout and "Where to read more" do not list `docs/api-reference/`,
`docs/postmortems/`, the glossary, CHANGELOG or CONTRIBUTING, and still call `docs/api.md` "the two
REST APIs" (README is not in this row; MV-06 and MV-07's golds change it). `docs/runbooks/usage-report.md`
still calls the report "outside this repository" while ADR 0020 and `mv-billing` make it (not new
files). `docs/runbooks/deploy.md` gains no rule against concurrent deploys (the API-stage postmortem
leaves it open). Docs for the integration pass to extend with the golds: the API reference pages
above, the glossary (sprites, link, ledger) and the CHANGELOG's "Unreleased".

**Hand-off notes.**

- Integration pass: the forbidden-string scan and the reference check are cheap to rerun
  (`rg -n -i -F -f <list>`; a script that resolves `services|common|docs|deploy|tools|tests|iam|sdk|
  statemachines|profiles|gate|bin` paths, markdown links and `ADR NNNN`). The re-probe should include
  the new docs: they are the most-read files for a fresh agent after the ADRs.
- New runbook names avoid the golds' (`retiring-a-rendition.md`, `stuck-assets.md`); new ADRs are
  0021-0026, leaving 0012-0014 to the golds.
