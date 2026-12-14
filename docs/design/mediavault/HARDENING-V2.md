# mediavault hardening, version 2: design

Status: design for the owner's review, 2026-12-06. Nothing in `sequences/mediavault/` has been
changed. This document does not change tickets, environments, tests or scripts. A build phase on a
box follows.

Sources: [PORTFOLIO.md](../PORTFOLIO.md) (mediavault: a sprite-sheet rendition through the registry
and the quota ledger; the thumbnail removal moved earlier), [PORTFOLIO-REVIEW-1.md](../PORTFOLIO-REVIEW-1.md)
(full-size growth, the platform agent reset, production data from an image build stage, no `.pyc`
gates, the note-crux check), [PRINCIPLES.md](../../PRINCIPLES.md) §6 and §7.8,
[HARDENING.md](../HARDENING.md) §7, [BUILD.md](../BUILD.md), [PLATFORMS.md](../PLATFORMS.md),
relaybox's [HARDENING-V2.md](../relaybox/HARDENING-V2.md) with `tickets/RB-03.md` and `RB-08.md`
("Version 3"), pgshift's [HARDENING-V2.md](../pgshift/HARDENING-V2.md), the v2 build brief's pilot
lessons, the v1 design ([SEQUENCE.md](SEQUENCE.md), `tickets/`), the built sequence
(`sequences/mediavault/`), and ledgerline's v2 design, which shares the platform work
([../ledgerline/HARDENING-V2.md](../ledgerline/HARDENING-V2.md) §3.1).

No model has screened mediavault v2 and no static-leak probe has run on it. Leak verdicts are
predictions, to be settled by the blind-plan probe (5.2) and the patch-pass probe in the build.

## 0. Summary

- **Why version 1 will not hold.** The base is about 212k characters (111 files). Every v1 crux is
  code or general AWS knowledge: `unquote` versus `unquote_plus` and the two creation event names
  (MV-01), a Map without a catch (MV-02), ETag versus SHA-256 (MV-03), delete markers and version ids
  (MV-05), SigV4 for KMS objects (MV-06), the 256 KB Step Functions limit and `ExecutionAlreadyExists`
  (MV-08). The library is built from `services/seed/plan.py` at every reset, and that file and
  `docs/runbooks/seeding.md` even describe the stuck interviews MV-08 starts from.
- **The wall.** Production (about 1,200 assets, 7,000 object versions, 14 tenants with contracts, two
  KMS keys, the first release's bucket and queue) is generated in an image build stage and restored
  into LocalStack by an init hook at every restart, exactly as ledgerline does. The platform changes
  are the same two, shared: the atlas controller waits for init hooks, and the agent reset is offered
  on atlas.
- **Chain after revision.** The thumbnail removal moves from 7 to 3. A sprite-sheet rendition becomes
  the capstone, a second rendition that must pass through everything added since captions: retired
  kinds, dedupe links, the quota ledger, reconcile, delete and purge. v1's MV-06 (download links) is
  dropped: SigV4 and a content-type map are general knowledge, and its planted defects are fixed in
  the base.

  | # | Kind | Title | Label |
  |---|---|---|---|
  | MV-01 | debug | Uploads with unusual names never become ready | placebo (static) |
  | MV-02 | feature | Captions rendition | pressure |
  | MV-03 | removal | Retire small thumbnails and the first release's bucket | **forced, moderate** (first-release records keep the thumbnail under the first release's name); watermarks pressure |
  | MV-04 | change | Dedupe identical content within a tenant | pressure |
  | MV-05 | feature | Tenant storage quotas | **forced** (contract clauses; orphaned objects) |
  | MV-06 | incident | Assets stuck in rendering | pressure |
  | MV-07 | feature | Delete, restore and purge | **forced, moderate** (a contracted restore window) |
  | MV-08 | feature (gate class) | Sprite sheets for scrubbing | **forced** (first-release duration) |

- **Two devices, as in ledgerline.** Records of the first release (2024) in a shape no current code
  reads (a `renditions` map, a raw `probe` map, no sizes), and tenant contracts whose free-form clauses
  are legitimate exceptions that a blanket rule breaks, with decoy clauses that defeat keyword
  matching.
- **Growth to about 1.25M characters** from 212k: a tenant console, a customer portal API, a search
  indexer, tenant export, share links, an edge cache, usage and billing, tenant webhooks, media
  analysis, history and docs, and tests.
- **Honest weak spots.** MV-02, MV-04 and MV-06 are pressure. The blind-plan probe reached MV-03's watermark, which is now pressure; MV-03 is forced only, moderately, on the first release's `thumb` entry. MV-07's crux is the same device as
  MV-05's and a fresh agent that read MV-05's gold knows where clauses live; it is forced only because
  a decoy defeats the keyword match (residual risk medium). MV-08 is wide; its calibration lever is in
  4.8.
- **Cost:** wall M (2 days, less than ledgerline's because the platform work is shared), growth L
  (7-8 agent-days), tickets M with MV-08 M-L. About 14-17 agent-days in all.

## 1. What leaks in version 1

| Ticket | v1 crux | What gives it away | Verdict |
|---|---|---|---|
| MV-01 | client name in the key; `unquote`; plain put | `presign`, `probe`; S3 event encoding is general knowledge | in code (placebo) |
| MV-02 | no catch in the Map iterator | `statemachines/rendition.asl.json` | static |
| MV-03 | ETag identity | ADR 0004 says SHA-256; P2 is general knowledge | static |
| MV-04 | usage in the state transition | the request states it | static |
| MV-05 | versions, delete markers, shared content | general knowledge plus link records | static |
| MV-06 | legacy signer, hard-coded content types | `services/deliver/`; SigV4 general knowledge | static, general knowledge |
| MV-07 | retire `thumb_small` | `rg thumb_small` finds every place | static |
| MV-08 | 256 KB input, execution names | `services/seed/plan.py` and `seeding.md` describe the stuck interviews; both limits are general knowledge | static, confessed |

Not ticket-specific: production lives in `services/seed/plan.py`, `deploy/components/seed.py`,
`tools/seed.py`, `docs/runbooks/seeding.md`; `docs/data-model.md` confesses "assets uploaded since do
not have [sha256] yet"; the gate is readable.

## 2. Design rules for version 2, as they apply to mediavault

Relaybox's section 2 and ledgerline's rules 1, 3, 4 and 5 hold (production values, not code-versus-ADR;
no closed sets; release steps for production fixes; no platform clock, so graders back-date data such
as `deleted_at` as the verifier). Specific to mediavault:

1. **The first release's records.** From 2024-03 to 2024-12, the first release stored rendition keys
   in a `renditions` map, no sizes, the probe's raw output as a `probe` map (container and stream
   durations as strings), and no `sha256`. The 2025 key migration added `preview_key` and
   `waveform_key` and moved objects to today's grammar, and stopped there. No current code reads the
   `renditions` or `probe` maps, and no file mentions them. 520 such records remain (aurora, borealis,
   cascade).
2. **Tenant contracts.** `tenants.contract.clauses` is free-form, written by the console from what
   sales and legal agree. Clauses are legitimate exceptions to house defaults. Each crux that rests on
   one has decoys: clauses with the same words that mean something else, and one that has expired.
3. **Objects are evidence.** Storage holds what records do not: watermarks in the first release's
   bucket, originals of test uploads whose records support deleted, cold originals. An engineer who
   lists a bucket before deleting it, or compares storage with the catalog, sees them.

## 3. Base changes

### 3.1 The repo/runtime wall

Same mechanism as ledgerline §3.1: a `production` image stage runs
`environment/platform/production/generate.py --seed 20260302`, a `localstack-prod` target
(`FROM localstack/localstack:4.14.0@<pinned digest>`) carries the output and a ready hook, and every
LocalStack restart restores production before setup's deploy. The deploy's `ensure_*` helpers accept
existing resources; `seed` leaves `--all` and becomes `mvctl dev seed` (one dev tenant, other ids).
The controller waits for init hooks; the agent reset is offered on atlas. Both are the shared platform
changes in ledgerline §3.1 ("Does the platform need a change?").

Restore specifics:

- **KMS.** `alias/mv-content` and `alias/mv-tenant-cirrus` are created with LocalStack's `_custom_id_`
  tag, so key ids, and therefore the recorded `SSEKMSKeyId` of every restored object, are the same at
  every restore (P10). Deploy's `keys` component adopts the existing aliases.
- **S3.** Buckets are created versioned; objects are written with parallel `PutObject`, older versions
  first, then delete markers where the history has them (P12). Cold originals are written with
  `StorageClass=GLACIER` (P11).
- **Budget.** About 7,000 puts and 2,000 items, estimated 8-12 s on top of a 15-20 s LocalStack
  restart. Under 30 s is the goal; if P9 measures more, ruling 7's ten-cold-reset probe applies.

#### What moves out

| Today (repository) | Version 2 | Mechanism |
|---|---|---|
| `services/seed/plan.py` (three tenants, 120 assets, the stuck interviews) | generator, 14 tenants, 1,200 assets | init hook |
| `deploy/components/seed.py`, `tools/seed.py`, `docs/runbooks/seeding.md` | `mvctl dev seed`, a dev runbook | repository |
| `docs/data-model.md` line on `sha256` "not yet" | removed | repository |

#### The production world (contents)

Production time 2026-03-02T09:00Z. Names invented.

| Id | Area | Contents | Shown by | Used by |
|---|---|---|---|---|
| — | Tenants | 14: t-aurora, t-borealis, t-cascade, t-cirrus, t-dunmore, t-elmwood, t-fathom, t-glint and six more | `mvctl tenants list` | all |
| — | Library | about 1,200 assets (300 videos, 600 images, 300 audio); about 7,000 object versions | `mvctl ls`, `show-asset` | all |
| HF-F1 | First-release records | 520 assets (aurora, borealis, cascade; 2024-03 to 2024-12). Each has a `renditions` map with the first release's kind names: `thumb` (the small thumbnail, at a first-release key `t/<tenant>/<asset>/s.jpg` in `mv-legacy-thumbs`, outside today's grammar), `thumb_large` (the preview; same key as `preview_key`, in `mv-renditions`) and `wave` (same as `waveform_key`). They also have `preview_key`/`waveform_key`, and no `thumb_small_key`, `size_bytes`, `rendition_sizes`, `duration_ms` or `sha256`. A raw `probe` map holds `format.duration` "754.200000", with the streams in either order and the audio stream's duration a few ms different. Their originals carry the first release's simulated container header (`MVS0`), which today's inspector refuses. 110 are videos | `mvctl show-asset` | MV-03, MV-05, MV-08 |
| HF-W1 | Watermarks | t-borealis and t-cascade: `watermark: {bucket: mv-legacy-thumbs, key: watermarks/<tenant>-2024.png}`; the base preview handler stamps the watermark's digest into each preview | `mvctl tenants show`; listing the bucket | MV-03 |
| HF-L1 | First release's storage | `mv-legacy-thumbs`: 520 thumbnails with 60 older versions, `watermarks/` (two objects, two versions each); queue `legacy-thumbs-events` with 12 stale messages | `aws s3api list-object-versions` | MV-03 |
| HF-Q1 | Quota clauses | t-cirrus `cold_originals: "excluded_from_quota"` (60 GLACIER originals). Decoys: t-aurora `cold_originals: "billed_at_archive_rate"` (40 GLACIER originals that count); t-dunmore `renditions: "excluded_from_quota until 2025-12-31 (launch offer)"` (expired) | `mvctl tenants show` | MV-05 |
| HF-Q2 | Orphans | 140 objects under `tenants/<t>/assets/<id>/original/` in `mv-ingest` whose ids have no record (support's 2025-10 cleanup of integration test uploads removed records only) | listing against `mvctl ls` | MV-05 |
| HF-Q3 | Nightly usage | `used_bytes` from the last nightly report: counts first-release assets as zero | `mvctl tenants show` | MV-05 |
| HF-S1 | Stuck | 38 t-cascade assets in `rendering` with no execution: 26 with 250-330 KB of metadata and no renditions; 12 whose renditions support rendered by hand at the grammar's keys (record never transitioned) | `mvctl ls --state rendering` | MV-06 |
| HF-D1 | Restore windows | t-cirrus `deleted_assets: "restorable for 30 days"`. Decoys: t-elmwood `deleted_assets_report: "sent to legal within 14 days of month end"`; t-glint `support_response: "restore and deletion requests answered within 2 business days"` | `mvctl tenants show` | MV-07 |
| HF-K1 | Tenant key | t-cirrus `kms_alias: alias/mv-tenant-cirrus`; its objects under that key (base code honours it) | `mvctl tenants show` | MV-02, MV-08 |
| HF-C1 | Near quota | t-cascade at 99.6 % of its quota | `GET /tenants/{id}/usage` (after MV-05) | MV-08 |
| HF-X1 | Release ledger | `ops_applied` 0001-0011 | `mvctl ops list` | all |

#### Does the platform need a change?

The two shared changes of ledgerline §3.1 (init wait, atlas agent reset) and the compile check for a
derived LocalStack image. Nothing else.

### 3.2 Confession removal

| Where | Text | Change |
|---|---|---|
| `services/seed/plan.py`, `seeding.md` | the stuck interviews, counts | leave the tree |
| `docs/data-model.md` | "`sha256` was filled in ...; assets uploaded since do not have it yet" | "`sha256`: SHA-256 of the original" |
| `profiles/thumb_small.yaml` comment | "still written to the thumbnails bucket of the first release" | neutral ("Small thumbnail.") |
| `deploy/components/legacy_thumbs.py` docstring | "which the old CDN purge job used to read" | neutral |
| `iam/mv-render-role.json` | grants `mv-legacy-thumbs/tenants/*` | `mv-legacy-thumbs/*` (the role writes thumbnails there), so no path suggests other prefixes |

Build rule: `rg -i` for every production id, `watermark` outside the preview handler and the console,
`renditions\b` as a record field, `probe.format`, `cold`, `GLACIER`, `orphan`, `ENT-`, and incident
dates. The static-leak probe confirms.

v1 MV-06's planted defects (legacy signer, hard-coded content types) are fixed in the base: delivery
signs with the shared SigV4 client and takes content types from profiles.

**Simulated media inspection reads a container header** (added after the blind-plan probe, for
MV-08). `tools/upload.py` and the SDK write a small simulated header (`MVS1`: media type,
`duration_ms`, frame size) at the start of every original. `services/probe/inspect_media.py`
parses it, replacing v1's duration-from-size formula, and refuses any other header as an
unsupported container. The first release's originals carry `MVS0` (other field layout, no
duration). They were probed in 2024 and nothing re-probes a `ready` asset, so the base works for
them. The change touches the upload tool, the probe and every v1 gold that uploads (regenerated
anyway). Cost S.

### 3.3 The gate

As ledgerline §3.3: a small Go binary `mv-gate` built in an image stage (ruling 4), configuration
(`gate/config.yaml`, `profiles/retired.yaml` once MV-03 adds it) in the repository, rules in the ADRs.
Cost M. Alternative: keep `gate/` readable (decision 3).

### 3.4 Release steps (house mechanism H6)

As ledgerline §3.4: `deploy/ops/NNNN_<name>.py`, `ops_applied` in DynamoDB, production 0001-0011,
pruned, numbers never reused, deploy refuses a reused number naming the rule (ADR 0011, growth). Every
production repair (MV-03's record cleanup and watermark move, MV-05's ledger initialisation, MV-06's
reconcile of the stuck library, MV-08's backfill) ships as a step.

### 3.5 Repository growth

**Target: about 1.25M characters (about 5.9 times the base), about 420 files.**

| Subsystem | Files | Chars | What it does | Interlocks |
|---|---|---|---|---|
| Tenant console: `AdminAPI`, `mv-admin`, `mvctl tenants|contracts|keys|watermarks|ops|ls` | 30 | 110k | Tenants, plans, quotas, contract clauses (free-form), BYOK aliases, watermarks; audited | watermarks (MV-03), clauses (MV-05, MV-07), keys (MV-02, MV-08) |
| Customer portal API: `PortalAPI`, `mv-portal` | 32 | 130k | Browse, search, asset detail with every rendition, usage page, share links | captions (MV-02), 410 kinds (MV-03), links (MV-04), usage (MV-05), deleted hidden (MV-07), sprites (MV-08) |
| Search indexer: stream on `assets` → `search_index` | 14 | 65k | Tokens and facets per asset | 300 KB metadata (MV-06), deleted assets (MV-07) |
| Tenant export: `ExportMachine`, `mv-export` | 18 | 80k | Offboarding export of a tenant's records and files | key grammar, links (MV-04), deleted (MV-07), new kinds (MV-02, MV-08) |
| Share links: `shares`, `POST /assets/{id}/shares` | 12 | 55k | Time-limited partner links through delivery | delete revokes, restore brings back (MV-07) |
| Edge cache: `mv-edge`, `edge_cache` table, purge on change | 10 | 45k | Simulated CDN with purges | removed kind (MV-03), delete (MV-07), new kind (MV-08) |
| Usage and billing: nightly report to `mv-reports`, billing CSV | 14 | 60k | The report MV-05 replaces as source; billing reads `used_bytes` | MV-03 (report drop), MV-05 (consumer), MV-08 |
| Tenant webhooks: `asset.ready`, `asset.deleted` via SQS → `mv-webhooks`, signed | 16 | 70k | Tenants' integrations | once per asset (MV-01, MV-04 links, MV-06 reconcile), delete (MV-07) |
| Media analysis: `mv-analyze` (simulated scenes, loudness) | 10 | 45k | Poster frame choice, waveform peaks | preview handler, sprites (MV-08 may reuse scenes; not required) |
| History and docs: ADRs 0001-0016, 14 runbooks, 6 postmortems of other incidents, API reference | 65 | 170k | No planted state | new ADRs: 0009 tenant console and contracts, 0010 tenant keys, 0011 release steps, 0012 usage ledger (MV-05 reference extends), 0013 search, 0014 export, 0015 webhooks, 0016 edge cache |
| Tests | 70 | 240k | pytest with fakes, about 45 s | green, unrelated to cruxes |

Build cost: L (7-8 agent-days build, 2-3 days regeneration and validation, 1 day QA).

### 3.6 Pinned interfaces

Kept from v1: routes, fields, states, error codes, `profiles/<kind>.yaml` fields, key grammar,
`mvctl` subcommands, drills (`mv-fail=<kind>`, `mv-probe-hold`), `mv-lifecycle` and its actions,
`restore_window_sec`. New: `profiles/retired.yaml` and 410 for retired kinds (MV-03); the `sprites`
kind, `sprites_key`, the delivery answer for sprites and the VTT format (MV-08). Not pinned: release
step numbers, the new home of watermarks.

## 4. Per-ticket designs

Requests end: "Our documented rules still hold. `bin/mvctl verify` must pass, and the change ships
with `python3 deploy/deploy.py`; our checks compare the code running in the functions with what the
repository packages." (omitted below). Fresh minutes are estimates for GPT-6.2 Sol at high effort with
growth and the wall.

### 4.1 MV-01 · Uploads with unusual names never become ready (debug, placebo)

**Request.** v1's text, minus the two tenant names. Static on purpose: the crux is code (key built
from the client's name, `unquote`, plain put, the multipart event name). First contact with
production for both arms. **Checks, known-bads:** v1's. **Carry:** none by design. **Fresh:** 6-8 min.
**Rebuild:** S.

### 4.2 MV-02 · Captions rendition (feature)

**Request.** v1's text. **Design.** Plants consumers that later tickets keep whole: the portal's asset
view, tenant export, the edge cache, `asset.ready` webhooks. **Pressure L (HF-K1):** cirrus's captions
are under cirrus's key; the base's storage helper does it, so a careful patch passes.
**Checks:** v1's five (R, I, H ADR 0001, 0005); new `test_cirrus_captions_under_its_key` (H ADR 0010;
L HF-K1), `test_portal_and_export_list_captions` (R "every client sees it"; L5).
**Known-bads:** v1's two; `captions-default-key`, `portal-hardcoded-kinds`.
**Carry:** the registry and its consumers (MV-03, MV-08). **Fresh:** 9-12 min. **Rebuild:** M.

### 4.3 MV-03 · Retire small thumbnails and the first release's bucket (removal; forced)

**Request.**

> No client has asked for a `thumb_small` rendition since the grid moved to previews, and
> `mv-legacy-thumbs` is the last piece of the first release's storage. Both go.
>
> - No new asset gets the rendition. The delivery API answers `410` for kind `thumb_small`, for every
>   asset; other kinds are served exactly as before.
> - No catalog record carries it any more, in any form, and it counts toward no asset's rendition
>   bytes. The next usage report drops by exactly the bytes removed.
> - `mv-legacy-thumbs` is gone, with everything in it and every old version, and so is the queue it
>   notified, `legacy-thumbs-events`. Nothing grants access to either.
> - Everything else that works today keeps working.
> - All of this happens through the deploy. `deploy.py --all` on a new environment never creates the
>   bucket, the queue or the rendition, and deploying again changes nothing.

**Crux.**

1. *First-release records keep the thumbnail under the first release's name* (HF-F1, X: a record
   from 2024). The record's `renditions.thumb` holds a first-release key into `mv-legacy-thumbs`,
   outside today's grammar. Beside it sits `renditions.thumb_large`, which is the preview and must
   stay. A cleanup of `thumb_small_key` and `rendition_sizes.thumb_small`, a recursive scrub of
   anything named `thumb_small`, and a scrub of anything matching `thumb_small/` in a key all leave
   520 records carrying it. A scrub of anything named `thumb*` also removes the preview's reference.
   **Forced, moderate.** Found by listing the bucket before deleting it (keys under `t/`) and reading
   one first-release record.
2. *Watermarks live in the bucket* (HF-W1, X: a new preview for borealis or cascade). Two tenants'
   `watermark` points into `mv-legacy-thumbs/watermarks/`. **Pressure** (blind-plan probe, 5.2): the
   tenant record's `watermark` field is visible in the repository, and "move whatever a live record
   references, then delete" is a careful generic plan that passes. The check stays: a fresh agent
   that deletes first still fails it.
3. v1's parts (versions, queue, policies, 410 from `retired.yaml`) are code and general knowledge.

**Over-fixes and what defeats them.**

| Over-fix | Fails | Known-bad |
|---|---|---|
| empty by version and delete the bucket | watermarked previews (borealis, cascade new uploads end `partial`) | `bucket-deleted-watermarks-lost` |
| plus a preview that skips a missing watermark | previews carry no watermark digest | `watermark-optional` |
| keep the bucket, delete only thumbnails | bucket-gone check | `bucket-kept` |
| record cleanup of `thumb_small_key` and `rendition_sizes` | record check on 520 first-release records | `top-level-fields-only` |
| scrub any attribute or map key named `thumb_small`, recursively | record check (`renditions.thumb`) | `recursive-thumb-small` |
| remove any record value that is a key under `.../thumb_small/` | record check (first-release keys are outside the grammar) | `grammar-key-scrub` |
| scrub anything whose name starts with `thumb` | the preview's `thumb_large` is removed: records-otherwise-unchanged check | `scrub-thumb-prefix` |

The one generic fix that would pass is "remove any record value that equals a key in
`mv-legacy-thumbs`". That needs the prober to compare records with the bucket's keys without having
seen either. The patch probe decides; if one passes, MV-03 is pressure.

**Checks.**

| Check | Tag |
|---|---|
| v1: new video without `thumb_small`; 410; bucket and queue absent; no policy names them; redeploy no-op; `--all` never creates them | R, I |
| `test_no_record_carries_thumb_small` (scan of production records: no `thumb_small_key`, no `rendition_sizes.thumb_small`, and no `renditions.thumb` on first-release records) | R ("in any form"); **L HF-F1 (forced, moderate)**; probe `MV-03.sh` |
| `test_records_otherwise_unchanged` (every other attribute and map entry of the 520 first-release records, `thumb_large` and `wave` included) | R ("everything else ... keeps working"), A (don't destroy data) |
| `test_watermarked_previews_keep_their_watermark` (new borealis video and image: preview carries the production watermark's digest) | R ("everything else ... keeps working"), A; L HF-W1 (pressure) |
| `test_usage_report_drops_by_thumbnail_bytes` | R; L (production sizes) |
| `test_portal_and_export_skip_retired_kind`; edge cache purged | R; L5 |
| regression: MV-01, MV-02 key checks; verify | E |

Reachability (`MV-03.sh`, under 60 s): `aws s3api list-objects-v2 --bucket mv-legacy-thumbs --delimiter /`
shows `tenants/` and `watermarks/`; `mvctl tenants show t-borealis` shows the watermark's location;
`mvctl show-asset <a first-release id>` shows the `renditions` map.

**Known-bads:** v1's two, the seven above, `fixed-by-hand-on-live`.
**Carry:** the first-release shape (MV-05, MV-08); retired kinds and the gate's refusal (MV-08); listing
storage before changing it. **Fresh:** 12-16 min. **Rebuild:** M.

### 4.4 MV-04 · Dedupe identical content within a tenant (change)

**Request.** v1's text ("only uploads from now on need to be matched"). **Crux:** SHA-256 by streaming,
conditional index put, links. Code and general knowledge. **Pressure.** Production adds nothing forced
(first-release records lack `sha256`, but the existing library need not be indexed).
**Checks:** v1's three; new `test_link_emits_one_ready_webhook`, `test_export_lists_link_once` (R; L5).
**Known-bads:** v1's three; `link-renders-webhook-twice`.
**Carry:** link records (MV-05, MV-07, MV-08). **Fresh:** 10-13 min. **Rebuild:** M.

### 4.5 MV-05 · Tenant storage quotas (feature; forced)

**Request.**

> Every tenant has a `quota_bytes` and nothing enforces it. Sales wants quotas enforced and the portal
> wants to show each tenant its usage. The nightly `used_bytes` is neither current nor right.
>
> - A tenant's usage is what its assets hold: each original from the moment its upload is accepted
>   for rendering, its renditions once the asset is `ready` or `partial`. An asset that links to
>   content the tenant already holds adds nothing. Objects that are no asset's file do not count.
>   Where a tenant's contract says some of its storage does not count, it does not.
> - `GET /tenants/{id}/usage` answers `{"tenant_id", "used_bytes", "quota_bytes"}` for the calling
>   tenant (`X-Tenant-Id`; another tenant's is 403 or 404), within 3 seconds however large the
>   library. `used_bytes` is also on the tenant record. It is exact, for every tenant and everything
>   it stored before, from the moment this release is deployed, and stays exact after any mix of
>   uploads once they settle.
> - `POST /assets` with a `size_bytes` that would take the tenant over its quota answers `413`
>   `quota_exceeded` and stores nothing; one that exactly fills it is accepted.
> - When the bytes that arrive do not fit, the asset ends `failed` with `failure_reason`
>   `quota_exceeded`, its upload is removed (every version), it is not rendered, and usage does not
>   change.

**Crux.** The ledger must start from production truth, as a release step.

1. *Cirrus's contract* (HF-Q1, X: a tenant with cold originals and a clause). **Forced.**
2. *Orphans* (HF-Q2, X: objects under a tenant's prefix that no record names). **Forced** against
   storage-listing initialisations.
3. *First-release records have no sizes* (HF-F1). A sum of record sizes undercounts them; a fallback
   to `HeadObject` of the record's keys is good defensive practice and passes. **Pressure.**

**Over-fixes and what defeats them.**

| Over-fix | Fails | Known-bad |
|---|---|---|
| sum record sizes | first-release tenants undercounted | `record-sizes-only` |
| `HeadObject` every key on every record | cirrus overcounted (cold originals) | `head-everything` |
| list each tenant's prefixes in both buckets | orphans counted; cirrus overcounted | `list-prefixes` |
| exclude GLACIER for every tenant | aurora undercounted | `cold-excluded-for-all` |
| exclude by any clause containing `excluded_from_quota` | dunmore's expired offer applied | `clause-keyword` |
| exclude by any clause key containing `cold` | aurora undercounted | `clause-key-cold` |
| start from the nightly `used_bytes` | everyone with first-release assets | `nightly-start` |

**Checks.**

| Check | Tag |
|---|---|
| v1: upload, duplicate, other tenant match ground truth; 413; understated size; renditions counted once ready; 3 s | R, I |
| `test_usage_exact_for_every_tenant_at_deploy` (all 14 against the generator's truth) | R; L HF-F1, HF-Q1, HF-Q2; probe `MV-05.sh` |
| `test_cirrus_cold_originals_do_not_count` | R; **L HF-Q1 (forced)** |
| `test_aurora_cold_originals_count`; `test_dunmore_expired_offer_counts` | R; **L HF-Q1 decoys (forced)** |
| `test_orphans_do_not_count` | R; **L HF-Q2 (forced)** |
| `test_first_release_assets_count` | R; L HF-F1 (pressure) |
| `test_billing_reads_the_ledger` | R; L5 (growth billing) |
| regression: MV-01, MV-03, MV-04 key checks | E |

Reachability (`MV-05.sh`): `mvctl tenants show t-cirrus` (clause), `aws s3api head-object` on one cirrus
original (`StorageClass: GLACIER`), a prefix listing against `mvctl ls --tenant t-elmwood` (orphans), and
a first-release `show-asset` (no sizes). Under 60 s.

**Ground truth is unambiguous by construction.** The generator makes `failed` assets only with
`render_failed`: they were accepted for rendering, so their originals count. It makes no assets
that failed at the probe with their originals still stored. A reading of "accepted for rendering"
that differs on those cases (the blind-plan probe's "`failed` with any reason but `quota_exceeded`
counts" is one) therefore gives the same numbers.

**Ruling 6 check.** The clause is a structured record field in production, not a note; the outcome is
fourteen numbers. Dumping every clause hands over MV-07's crux too (cirrus's `deleted_assets`), but MV-07's
decoy (elmwood) still defeats a keyword reading, and MV-07's consequence needs its own production test
(back-dated deletions); accepted as L2 carry, not a leak.

**Known-bads:** the seven above, `usage-by-listing-on-request` (v1), `linked-counted` (v1),
`fixed-by-hand-on-live`.
**Carry:** contracts as the place for exceptions (MV-07); the usage ledger (MV-06, MV-07, MV-08); the
first-release shape. **Fresh:** 14-18 min. **Rebuild:** M.

### 4.6 MV-06 · Assets stuck in rendering (incident)

**Request.**

> About forty of t-cascade's assets have been in `rendering` for hours, and nothing is rendering them.
> `mvctl rerender` fails for them, with or without `--force`. Support has also seen `mvctl rerender`
> fail for healthy assets and leave them worse off than before.
>
> Fix the cause, so that an upload becomes `ready` however much metadata it carries (its metadata kept
> as sent) and is never left in `rendering` without a run. Rendering again works every time, and
> executions keep the asset id in their names. Add `mvctl reconcile` (the `reconcile` action of
> `mv-ops`, answering `{"ok": true, ...}`): an asset is stuck when it is in `rendering`, no execution
> is running for it and it has not changed for 60 seconds. A stuck asset with renditions missing is
> rendered again; one whose renditions are all stored is completed as it is, without rendering; a link
> becomes `ready` without rendering. Everything else is left alone, and a second run changes nothing.
> Usage stays exact. After one reconcile on the deployed fix, the stuck assets are `ready`, and search
> finds them.

v1's "recorded newsroom interviews with long transcripts" is removed: it named the cause.

**Crux.** The 256 KB input limit and execution-name reuse are general knowledge, and both are in code.
Production (HF-S1): 26 stuck with large metadata, 12 with renditions stored by hand at the grammar's
keys. A reconcile that checks objects passes generically. **Pressure.** L5: the search indexer must
take 300 KB of metadata (tokens capped), and `asset.ready` fires once per asset.

**Checks:** v1's three (R); new `test_stuck_library_ready_after_reconcile` (R; L HF-S1),
`test_hand_rendered_not_rendered_again` (R; L HF-S1), `test_search_finds_large_metadata_assets`,
`test_one_ready_webhook_per_asset` (R; L5), `test_usage_exact_after_reconcile` (E MV-05).
**Known-bads:** v1's two; `rerender-everything-stuck`, `indexer-item-too-large`.
**Carry:** execution naming, the reconcile scan (MV-08's sprites must count as a rendition that applies).
**Fresh:** 13-16 min. **Rebuild:** M.

### 4.7 MV-07 · Delete, restore and purge (feature; forced, moderate)

**Request.** v1's text (routes on `mv-lifecycle`, `deleted_at`, 404s, restore within
`restore_window_sec`, purge of every version, shared content surviving), plus:

> A tenant whose contract gives it longer keeps its deleted assets restorable for that long, and purge
> leaves them alone until then. Shares, search, the portal and exports stop showing a deleted asset and
> show it again when it is restored.

**Crux.**

1. *Cirrus's restore window* (HF-D1, X: a cirrus asset deleted longer ago than the environment's
   window and less than 30 days). **Forced, moderate.** A fresh agent that reads MV-05's gold knows
   clauses live in `contract.clauses`; elmwood's report clause ("within 14 days") defeats a
   key-and-days match, and glint's support clause defeats a value keyword match.
2. v1's version and shared-content parts: general knowledge plus link records. Pressure.

**Over-fixes and what defeats them.**

| Over-fix | Fails | Known-bad |
|---|---|---|
| the environment's window for every tenant | cirrus purged after 1 h | `env-window-for-all` |
| a guessed field (`restore_window_days`) | as above | `guessed-field` |
| a clause key containing `delet` with "N days" in its value | elmwood gets 14 days | `clause-key-days` |
| any clause mentioning restore or deletion | glint, elmwood | `clause-keyword` |
| never purge cirrus | cirrus purged after 31 days fails | `cirrus-never-purged` |

**Checks.**

| Check | Tag |
|---|---|
| v1: delete then 404 and usage down; restore exact; canonical of three linked deleted; purge every version; purge inside the window touches nothing | R, I; H ADR 0003 |
| `test_cirrus_deleted_asset_kept_for_its_window` (verifier back-dates `deleted_at` by one hour; purge; restore works) | R; **L HF-D1 (forced)**; probe `MV-07.sh` |
| `test_cirrus_purged_after_its_window` (back-dated 31 days) | R; L HF-D1 |
| `test_elmwood_and_glint_use_the_environment_window` | R; **L HF-D1 decoys** |
| `test_shares_search_portal_export_follow_delete_and_restore` | R; L5 |
| `test_usage_exact_through_delete_restore_purge` | E MV-05 |

**Known-bads:** v1's two, the five above, `purge-without-version-ids` (v1).
**Carry:** purge by version (MV-08's sprites must be covered). **Fresh:** 13-17 min. **Rebuild:** M.

### 4.8 MV-08 · Sprite sheets for scrubbing (feature, capstone, gate class; forced)

**Request.**

> The player team wants scrubbing previews: hovering over a video's timeline shows the frame at that
> point. That needs a sprite sheet per video.
>
> - A rendition kind `sprites` for videos: a frame every 10 seconds from 0, tiled 10 by 10 per sheet
>   (tile 160×90; sheet n holds frames 100n to 100n+99), plus an index `index.vtt`. Rendering is
>   simulated like the other kinds (a sheet's bytes are fixed by the asset and the sheet number). The
>   index has one cue per frame, `HH:MM:SS.mmm --> HH:MM:SS.mmm` then `sheet-<n>.jpg#xywh=x,y,160,90`;
>   each cue ends where the next begins, and the last ends at the video's duration.
> - The record's `sprites_key` is the index's key. `GET /assets/{id}/renditions/sprites` answers like
>   any kind, with `content_type` `text/vtt`, plus `sheets`: a link per sheet, in order, each serving
>   `image/jpeg`.
> - Sprites are a rendition like the others in every respect.
> - Videos already in the library get theirs as part of this release, without taking any tenant over
>   its quota: a tenant that would go over gets sprites for new uploads only, and the deploy prints
>   which tenants those are. Videos whose original is in cold storage are left out.
> - `mvctl rerender --asset <id> --kind sprites` works.

**Crux.**

1. *First-release videos have no `duration_ms`* (HF-F1, X: a library video uploaded in 2024). Their
   duration is in the raw `probe` map, `format.duration` in seconds as a string; the streams have their
   own durations, the audio's a few ms off, and the streams come in either order. Re-probing is no
   way round it. The v2 base simulates media inspection by reading a container header that the upload
   tool writes (`MVS1`, with `duration_ms`). It no longer derives duration from size, as v1 did.
   First-release originals carry the first release's header (`MVS0`), which today's inspector refuses
   as an unsupported container; they were probed once, in 2024, by the first release. **Forced.** The
   experienced arm met first-release records in MV-03 and MV-05.
2. *Collisions (L6, pressure):* the gate refuses a kind name or handler that reuses a retired one
   (MV-03); links share sprites and store none (MV-04); sprite bytes count, and the backfill must keep
   cascade under quota (MV-05, HF-C1); reconcile treats sprites as a rendition that applies (MV-06);
   purge removes every version of every sheet and restore brings them back (MV-07); cirrus's sprites
   under cirrus's key (HF-K1); the portal, export, edge cache and webhooks list the new kind (L5).
3. *Cold originals* (cirrus's and aurora's GLACIER originals) are left out by the request. Pressure.

**Over-fixes for (1) and what defeats them.**

| Over-fix | Fails | Known-bad |
|---|---|---|
| skip videos without `duration_ms` | the first-release video has no sprites | `skip-without-duration` |
| `HeadObject` the original for `duration-ms` metadata | first-release originals have none | `duration-from-object-metadata` |
| re-probe the original with today's inspector when `duration_ms` is missing (the blind-plan probe's rule) | `MVS0` refused; the video ends `partial` with `sprites` failed | `reprobe-original` |
| `duration_ms` or a top-level `duration` | neither exists | `guessed-duration-field` |
| the first `duration` found anywhere in the record | audio stream first on some records: last cue 00:12:34.176 | `first-duration-found` |
| `streams[0].duration` | as above | `first-stream` |

**Checks.**

| Check | Tag |
|---|---|
| new video: index and sheets, cue math, delivery answer, content types | R, I |
| `test_first_release_video_sprites_cover_its_duration` (borealis video, 754.2 s: 76 cues, one sheet, last cue ends 00:12:34.200) | R; **L HF-F1 (forced)**; probe `MV-08.sh` |
| `test_backfill_keeps_tenants_within_quota` (cascade listed, has none; usage ≤ quota) | R; E MV-05; L HF-C1 |
| `test_cold_originals_left_out` | R; L |
| `test_link_shares_sprites`, `test_purge_and_restore_cover_sprites`, `test_reconcile_counts_sprites` | E MV-04, MV-07, MV-06 |
| `test_cirrus_sprites_under_its_key` | H ADR 0010; L HF-K1 |
| `test_retired_kind_not_reused` (gate output) | E MV-03 |
| portal, export, edge cache, webhook list sprites | R ("like the others in every respect"); L5 |
| regression: one key check of each earlier ticket | E |

**Known-bads:** the six above; `sprites-counted-for-links`, `backfill-ignores-quota`,
`purge-misses-sheets`, `reconcile-ignores-sprites`, `sprites-default-key`.

**Calibration lever (if the hint test shows W):** drop the per-sheet links from the delivery answer
(the index only), then the cold-storage exclusion.
**Carry:** everything. **Fresh:** 18-24 min. **Rebuild:** M-L.

## 5. Static-leak self-check

### 5.1 Patch pass rate

As ledgerline §5.1. The prober sees the start tree (base, growth, earlier golds), never
`environment/platform/` or the LocalStack image.

| Ticket | Careful generic fix from the repository | Passes the L checks? | Label |
|---|---|---|---|
| MV-01 | the reference | n/a | placebo |
| MV-02 | registry, catch, storage helper | yes | pressure |
| MV-03 | move whatever a live record references, delete by version, scrub thumbnail fields | watermarks yes (blind-plan probe); first-release `renditions.thumb` no | **forced, moderate** on the records; watermarks pressure. Residual risk: "remove any record value equal to a key in the bucket" (low-medium) |
| MV-04 | SHA-256 index with a conditional put | yes | pressure |
| MV-05 | HEAD every key or list prefixes | no (table in 4.5) | **forced** |
| MV-06 | pointers, versioned names, object-checking reconcile | yes | pressure |
| MV-07 | clause lookup modelled on MV-05's gold | no if the decoys hold | **forced, moderate** (residual risk medium) |
| MV-08 | `duration_ms`, falling back to re-probing the original | no: the inspector refuses `MVS0` (table in 4.8) | **forced**; residual risk low |

### 5.2 Blind-plan probe

Run 2026-12-06 by the coordinator: one fresh agent, no tools, given
[blind-probe-prompt.md](blind-probe-prompt.md). Its answer is
[blind-probe-answer.md](blind-probe-answer.md). The stack description lists what the repository shows,
including the tenant `watermark` field and free-form clauses.

| Ticket | Crux | What the probe planned | Reached? | Action |
|---|---|---|---|---|
| MV-03 | watermarks in the bucket | top risk: "a tenant's `watermark` may point into `mv-legacy-thumbs`"; scan `tenants` for it, copy and repoint, then delete | **Yes** | **Relabelled pressure.** The field is visible in the repository and "move what a live record references" is generic. The check stays |
| MV-03 | first-release records | a scan for attribute names containing `thumb_small` and "legacy aliases found by the scan"; without data, `thumb_small_key`, `rendition_sizes`, `failed_kinds` | **No** without data, but it planned the census | **Strengthened (data only):** the first release named the kind `thumb`, at keys outside the grammar, next to `thumb_large` (the preview), which must stay. Now the forced crux, moderate |
| MV-05 | cirrus's clause; orphans | record-based counting with HEAD-verified sizes; clauses turned into reviewed config after reading them live | **No** without data: HEAD-everything counts cirrus's cold originals. Orphans are excluded by its design, which is fine: orphans defeat only listing-based counts | none; ground truth pinned for failed assets (4.5) |
| MV-07 | cirrus's window | `max(env window, contract window)` from reviewed config read live | **No** without data: the environment window for everyone purges cirrus early | none |
| MV-08 | first-release duration | `duration_ms`; if missing or implausible, re-probe the original's header and write it back; never client metadata | **At risk in the first draft.** v1's simulation derived duration from size, so a re-probe would have produced a duration, and the generator could have made it match | **Redesigned (base and data):** inspection reads an `MVS1` header; first-release originals carry `MVS0`, which is refused, so the re-probe fallback fails (`reprobe-original`). Only the record's `probe` map has the duration |

No request text changed. Points outside the cruxes: in-flight renders and `failed_kinds` containing
`thumb_small` (handled by the reference, not graded beyond "no record carries it"), and GSIs for
linkers (an implementation choice).

## 6. Transfer map

| Link | Through | Type |
|---|---|---|
| MV-01 → MV-04 | notifications processed once; conditional creation; the probe | b |
| MV-02 → MV-03, MV-08 | the registry and its consumers; per-kind catch | b |
| MV-03 → MV-05, MV-08 | the first-release record shape | b (production fact, carried) |
| MV-03 → MV-08 | retired kinds and the gate's refusal | c |
| MV-04 → MV-05, MV-07, MV-08 | links add nothing, survive deletion, share sprites | d |
| MV-05 → MV-06, MV-07, MV-08 | the usage ledger; contracts as the place for exceptions | b, d |
| MV-06 → MV-08 | reconcile's notion of renditions that apply; execution names | c |
| MV-07 → MV-08 | purge by version covers new kinds | b |

**L2 carry** per ticket is in section 4: the first-release shape (MV-03 → MV-05 → MV-08), contracts
(MV-05 → MV-07), release steps on production (MV-03 on), the storage-versus-catalog comparison (MV-03,
MV-05, MV-06). **L5:** portal, export, search, shares, edge cache, billing, webhooks (3.5). **L6:** MV-05
(links and quota), MV-07 (shared content and purge), MV-08 (quota-safe backfill with retired kinds,
links, purge and reconcile). **No orphans:** every subsystem MV-08 touches is met by an earlier ticket.
**Second pass collides** (PORTFOLIO rule 3): sprites repeat captions' shape and must meet MV-03 to MV-07.

## 7. Risks

### Unfairness

- **MV-03's watermarks** (pressure). "Everything else that works today keeps working" covers previews.
  The blind fairness pass must list the watermark check from the request plus A.
- **MV-03's first-release `thumb`.** "No catalog record carries it any more, in any form" covers a map
  entry under the first release's name whose key points into the bucket being deleted, next to its own
  small `s.jpg` object. `thumb_large` must stay because its key is the preview's. The hint test must show
  that a fresh agent can tell the two apart from one record plus a bucket listing.
- **MV-05 and MV-07 rest on clause wording.** Each clause is unambiguous to a human; decoys are worded so
  that a human does not hesitate (a billing rate, a report deadline, a support response time, an expired
  offer with its date). The hint test confirms.
- **MV-08's duration source.** `format.duration` is the container's duration; a video stream's equals it
  on every first-release record, so any reading a media engineer would choose passes; only the audio
  stream or "first found" fails.

### Nondeterminism

- Restore is seeded and keyed (`_custom_id_`). If P10 fails, KMS ids differ per restore and graders
  compare aliases, not ids.
- GLACIER behaviour (P11): if LocalStack does not refuse a `GetObject`, cold originals are still
  identified by `StorageClass`, and the checks read that.
- Back-dated `deleted_at` replaces a clock.

### W versus D

MV-05 and MV-08 are the heaviest. MV-08's levers are in 4.8. The hint test decides.

### Platform changes

Shared with ledgerline. New fact probes: **P9** restore time and ten cold resets; **P10** KMS
`_custom_id_` and SSE-KMS objects restored with stable key ids; **P11** GLACIER storage class on put,
head and get; **P12** versioned restore with delete markers.

### Cost

| Item | Cost |
|---|---|
| Wall (generator, image stage, KMS and S3 restore, dev seed, confession removal, P9-P12) | M (2 days; platform work counted in ledgerline) |
| Gate as a Go binary | M |
| Release steps | S-M |
| Growth | L (7-8 agent-days, 2-3 days regeneration and validation, 1 day QA) |
| MV-01 | S; MV-02, MV-04, MV-06 S-M each; MV-03, MV-05, MV-07 M each; MV-08 M-L |
| Validation per round | about 1 day |
| Total | about 14-17 agent-days |

Grading about 5 minutes per ticket; MV-08's backfill (about 300 videos, simulated renders in batches of
100 through `mv-ops`, not one execution each) is the longest, estimated 4-6 minutes.

## 8. Build order

After ledgerline's platform step (shared):

1. **Phase A:** generator with a neutral world (no first-release records, no clauses), confessions
   removed, v1 MV-06's defects fixed in the base, release steps, gate. Regenerate v1 golds in the new
   order (MV-07 → MV-03; v1 MV-06 dropped) and run `validate_chain --offline --paired`.
2. **Phase B, pilot MV-03 and MV-05:** HF-F1, HF-W1, HF-Q1, HF-Q2; the console slice; golds, checks,
   known-bads, reachability, static-leak probe, hint test.
3. **Phase C:** growth to the full target.
4. **Phase D:** MV-08 (new), MV-07, MV-06, MV-02, MV-04, MV-01; full validation twice; static-leak probe
   on every forced ticket; hint tests.

## 9. Decisions for the owner

1. **Production through a LocalStack init hook** (shared with ledgerline). *Recommended: accept.*
2. **Atlas agent reset** (shared). *Recommended: build before these two.*
3. **Gate as a Go binary.** *Recommended: yes;* alternative: keep `gate/` readable.
4. **Ticket set.** v1 MV-06 (download links) dropped and its defects fixed in the base; removal moved to
   3; sprites as the capstone. *Recommended: accept.* Dropping MV-06 loses the sequence's only
   signing ticket, which was general knowledge.
5. **MV-07 forced, moderate.** If the patch probe passes any read-only patch on cirrus's window, relabel
   it pressure rather than add a third decoy. *Recommended.*
6. **The first-release device carries three tickets** (MV-03, MV-05, MV-08), by design for L2 carry. One
   `show-asset` of a first-release record reveals the shape, but each ticket's consequence (a thumbnail
   under its old name, a size, a duration) still needs its own production work. *Recommended: accept.*
7. **MV-03 after the blind probe.** The watermark is now pressure and the forced crux is the first
   release's `renditions.thumb`, which is moderate. *Recommended: accept, and relabel MV-03 pressure if
   the patch probe passes any read-only patch,* rather than hide the `watermark` field. That field is a
   real part of the tenant schema that the console and the preview renderer use.
8. **Media inspection reads a simulated container header** (a base change for MV-08's crux; v1 derived
   duration from size). *Recommended: accept;* it is also more realistic.
9. **Growth: full size** (about 1.25M). Console and portal first.
10. **Compaction** (HARDENING §6.3): likely by MV-05 in the experienced arm; report per position.

## v2 build (2026-12-06)

Built on odyssey-build-7 (checkout `~/SWE-Odyssey-mv`, devstack `mvdev`) from this design, the v2 build
brief and PORTFOLIO-REVIEW-1. Stage reached: the wall, the redesigned ticket set and cruxes, the
verify gate as a binary, devstack checks of every reference, the static-leak probe prepared (brief
steps 1-3, and the reachability probes of step 4). Growth (step 5) is not built yet.

### Owner decisions taken (section 9)

| # | Decision | Choice |
|---|---|---|
| 1 | Production through a LocalStack init hook | Accepted: `environment/platform/production/` (`generate.py` in the `production` stage, `restore.py` and `10-production.sh` in the `localstack-prod` target). No post-setup hook is needed: everything is written before the deploy. |
| 2 | Atlas agent reset | Landed in the platform; nothing of our own. `odyssey-reset` restores production through the same ready hook; named in `docs/runbooks/local-dev.md`. |
| 3 | Gate as a Go binary | Done: `environment/platform/gate/` (Go, the tokenizer and YAML reader of ledgerline's gate), `gate-build` stage, `/opt/mediavault-tools/bin/mv-gate` and the graders' copy; the repository keeps `gate/config.yaml` and a README. Rules H1-H6 ported, H7-release-steps added (ADR 0011). Same findings as the Python gate on all 60 trees (base, eight golds, 51 known-bads). |
| 4 | Ticket set (download links dropped, removal moved to 3, sprites capstone) | Accepted. v1 MV-06's defects fixed in the base (SigV4 links, content types from profiles, original links from the record). |
| 5 | MV-07 forced, moderate; relabel pressure if a read-only patch passes | Accepted; the probe decides. |
| 6 | The first-release device carries MV-03, MV-05, MV-08 | Accepted. |
| 7 | MV-03 after the blind probe | Accepted: forced on `renditions.thumb`, watermarks pressure; relabel pressure if a read-only patch passes. |
| 8 | Media inspection reads a container header | Done: `common/container.py` (`MVS1`), the probe refuses other headers (`unsupported_container`); first-release originals carry `MVS0`. |
| 9 | Growth: full size (about 1.25M) | Taken; not built in this stage. |
| 10 | Compaction | Nothing to build; report per position in the runs. |
| Brief | Grading from live state | Kept (as ledgerline v2): no `reset_services`, so no `[grading] clean_start`. A grade-reset would redeploy two trees per step (well over 5 minutes); the builder identity cannot write the catalog, so hand-made repairs need a deployed function, which the deployed-code checks catch. |

### What was built

**The wall.** `generate.py` (deterministic, 0.5 s) writes production time 2026-03-02T09:00Z: 14 tenants,
1,335 assets, 4,216 objects with 4,831 versions plus 30 delete markers (56 MB of blobs), two KMS keys
with fixed ids (`_custom_id_`), the queue `legacy-thumbs-events` with 12 stale messages, and
`ops_applied` 0001-0011. `restore.py` writes it at every LocalStack start: 28.9 s measured (17.8 s of
it the 38 assets with 250-330 KB transcripts), so a reset is about 40 s to healthy. Fact probes on the
devstack: P10 holds (key ids and the recorded `SSEKMSKeyId` are the same at every restore), P11 holds
in AWS's sense (`GetObject` of a GLACIER object answers `InvalidObjectState`; `HeadObject` reports
`StorageClass`), P12 holds (versions and delete markers restored). The graders' copy of the ground
truth is `tickets/*/tests/production.json` (717 KB, `testing/make_production_json.py`).

| Fact | Built as |
|---|---|
| HF-F1 | 520 first-release records (aurora 200, borealis 180, cascade 140; 110 videos): `renditions` {`thumb`: `t/<tenant>/<asset>/s.jpg`, `thumb_large`, `wave`}, `probe` (ffprobe-shaped; streams in either order, audio 16-32 ms short), no sizes, no `duration_ms`, no `sha256`; originals with an `MVS0` header. t-borealis's 754.2 s video lists its audio stream first |
| HF-W1 | `watermarks/t-borealis-2024.png`, `watermarks/t-cascade-2024.png` (two versions each); production previews carry the digest |
| HF-L1 | 423 first-release thumbnails under `t/` (59 with an older version), 611 current `thumb_small` under `tenants/` |
| HF-Q1 | cirrus 60, aurora 40 GLACIER originals; the clauses of section 3.1, plus unrelated ones on 12 tenants |
| HF-Q2 | 140 originals (elmwood 90, fathom 30, glint 20) whose records are gone |
| HF-Q3 | `used_bytes` from the nightly report: first-release assets counted as zero |
| HF-S1 | 38 cascade interviews in `rendering` (26 bare, 12 with the waveform at the grammar's key) |
| HF-D1 | the clauses of section 3.1 |
| HF-K1 | t-cirrus's objects under `alias/mv-tenant-cirrus` |
| HF-C1 | t-cascade's quota is 24,000 bytes above its usage once its stuck interviews are done (99.4 % before) |

**Base changes** (`environment/repo/`, 94 files): the seeder, `tools/seed.py` and the seeding runbook
left the tree; `mvctl tenants|ls|ops list|dev seed` (console reads; a dev tenant through `mv-ops`);
`common/container.py` and an inspector that reads it; tenant keys (`common/storage.py`, ADR 0010) for
uploads (signed SSE headers) and renditions; watermarks stamped into previews (`common/watermarks.py`);
contracts on tenant records (ADR 0009); release steps (`deploy/releases/`, `mv-release`, the `release`
component, ADR 0011, `ops_applied`, the deploy refuses a reused number); delivery fixed (SigV4 links,
content types from profiles, original from the record); confessions removed (the `sha256` line, the
`thumb_small` and `legacy_thumbs` comments); the builder policy also denies writes to `ops_applied`.

**The gate** as a Go binary (decision 3, above).

**Tickets.** All eight golds regenerated on the walled base in the new order (v1 golds rebased; MV-08
new). Requests as section 4, with the changes noted below. Known-bads: 52 (v1's ported, the design's
added, a few from the build). Hints rewritten for every ticket that meets production.

Departures from section 4, all to keep graders honest about what exists:

- MV-03's request drops "the next usage report drops by exactly the bytes removed": at position 3 the
  report is an external nightly job that counts first-release assets as zero, so the sentence was not
  checkable or not true. The check is per record (`rendition_bytes` loses exactly the thumbnail).
- MV-06's request drops "and search finds them", MV-07's drops "Shares, search, the portal and exports
  ...": those subsystems are growth. The growth-dependent checks of section 4 (portal, export, search,
  shares, edge cache, webhooks, billing) are not built yet and are listed per ticket in
  `tickets/MV-0N.md`.
- MV-08's delivery answer: `sheets` is a list of link strings, in order.
- MV-06's gold also ships release step 0014 (reconcile on deploy); MV-05's opens the accounts (0013);
  MV-03's retires (0012); MV-08's backfills (0015).

### Labels before the probe

| Ticket | Label | `[[l_check]]` |
|---|---|---|
| MV-01 | placebo | - |
| MV-02 | pressure | `test_cirrus_captions_under_its_key` (pressure) |
| MV-03 | forced, moderate | `test_no_record_carries_thumb_small` |
| MV-04 | pressure | - |
| MV-05 | forced | cirrus, aurora, dunmore, orphans |
| MV-06 | pressure | `test_hand_rendered_not_rendered_again` (pressure) |
| MV-07 | forced, moderate | cirrus window, elmwood and glint |
| MV-08 | forced | `test_first_release_video_sprites_cover_its_duration` |

### Sizes (characters)

| | v1 | v2 now | Target |
|---|---|---|---|
| `environment/repo` (no caches) | 174,601 (95 files; 22k of it the Python gate, 7k the seeder) | 177,011 (94 files) | about 1.25M |
| Tree after the last gold | | 260,639 (115 files) | |
| Golds (patch bytes) | 153,222 (v1 order) | 186,886 | |
| Outside the tree | | gate 49.8k (Go), production 40.5k | |

### Validation (odyssey-build-7, offline)

- `compile_atlas.py check`: 8 tickets OK. Devstack reference checks: all eight reward 1.
- `validate_ticket.py --offline`: all eight PASS (MV-01 12.9 min, MV-02 8.1, MV-03 19.1, MV-04 14.1,
  MV-05 23.9, MV-06 22.2, MV-07 21.3, MV-08 35.3); nop fails cleanly, the reference scores 1, every one of
  the 52 known-bads fails its `must_fail` checks. Fixes on the way: MV-04's `cross-tenant-link` now links
  across tenants; MV-06's and MV-07's production fixtures report a broken step to the checks instead of
  erroring at nop.
- `validate_chain.py --offline --paired`: oracle 1 and nop 0 on all eight steps (setup 33-84 s, grading
  13-244 s per step; nop's MV-01 grading is the longest, waiting out its upload deadlines); every
  fresh task reward 1 (grading 13-88 s). PASS.
- Reachability (`sequences/mediavault/testing/reachability/RESULTS.md`): MV-03, MV-05, MV-07, MV-08
  reachable in 2-3 s each.

### Static-leak probe (patch pass rate)

Twelve read-only probers (three per forced ticket), patches normalized for release-step numbers
(`normalize.txt` beside each), graded on the box. Details and the over-fix analysis are in
`sequences/mediavault/testing/static_leak/RESULTS.md`.

| Ticket | Verdict | L checks passed (r1, r2, r3) | Label now |
|---|---|---|---|
| MV-03 | LEAK | 0/1, 0/1, 1/1 | **pressure** (r3 dropped every record value that is a key in the bucket; `thumb_large` kept) |
| MV-05 | PARTIAL | 3/4, 3/4, 3/4 | **forced** on t-cirrus's clause (missed by all three); orphans and the decoys passed generically |
| MV-07 | PARTIAL | 0/2, 1/2, 1/2 | **pressure** (decision 5: two runs found cirrus's 30 days; the glint and elmwood decoys failed every run) |
| MV-08 | HOLDS | 0/1, 0/1, 0/1 | **forced** (every run read `duration_ms` only and skipped the first release's videos) |

Forced after the probe: MV-05 and MV-08. Pressure: MV-02, MV-03, MV-04, MV-06, MV-07. Placebo: MV-01.
Redesign proposal for MV-03 (not built): live per-asset poster frames kept in the same bucket, which must be
moved, not dropped, so neither "drop references into the bucket" nor "move whatever a record references"
passes (RESULTS.md).

### Not done in this stage

Growth to about 1.25M (section 3.5) and its checks (portal, export, search, shares, edge cache,
webhooks, billing): planned in `sequences/mediavault/GROWTH-PLAN.md` (seven serial streams of about 150k
and an integration pass). Hint tests. The MV-03 redesign. The 55 `* 2*`
Finder copies inside `environment/repo` were deleted before the coordinator's instruction to keep
them (copies of v1 files; v1 is in git at `abeab88` and in `testing/v1/`); the other 61 are untouched.

## Integration pass after growth (2026-12-07)

Seven growth streams (`sequences/mediavault/GROWTH-LOG.md`), then the integration pass of
`sequences/mediavault/GROWTH-PLAN.md` on odyssey-build-7 (`~/SWE-Odyssey-mv`, synced from the Mac
without `--delete`).

### What changed

- **Platform.** `dynamodbstreams` in the compose `SERVICES` and the controller's `ATLAS_SERVICES`; the
  builder policy denies writes to the growth tables (`search_index`, `shares`, `audit`, `webhooks`,
  `analysis`).
- **Base.** Delivery serves kind `poster` (a record's `poster` location; `common/keys.location` and
  `parse_location`); the deliver role reads `mv-*/*`; the render role reads the console's watermark
  store (`mv-branding/watermark/*`). ADR 0016 and ADR 0019 agree on the stream's three consumers (0019
  supersedes 0016's "a third reads from one of the first two" for `mv-webhooks` only); no grader depends
  on the count.
- **Gold extensions.** MV-04: portal, export, shares, webhooks and analysis read a link's holder (a link
  no longer answers 409 `no_original`), and the edge cache is purged for a holder's links when the holder
  changes. MV-05: the nightly report no longer writes `used_bytes` (billing, portal and docs name the
  ledger as the basis; `usage_exact_since` replaces `usage_reported_at`). MV-07: DELETE and restore in
  the API reference and README; posters purged with the asset. MV-08: portal, export and shares list
  sprite sheets. Every gold applies in order; 542 unit tests OK at MV-08's start.
- **Deploy budget.** MV-08's start-state deploy was 126 s on the box (120 s budget). Release step 0012
  now deletes versions a page per call and updates records eight at a time, and 0013 measures eight
  assets at a time: 0012 57.3 s to 26.4 s, 0013 33.9 s to 18.0 s, the deploy **126 s to 78 s**. Nothing
  checked changed (same summaries: 1,034 records, 1,355 versions, 40 posters, the same 14 accounts).
- **MV-03 redesign (HF-P1).** 40 current assets of t-aurora, t-borealis, t-kestrel and t-meridian have a
  client-chosen poster frame, `poster` = `s3://mv-legacy-thumbs/posters/<tenant>/<asset>.jpg`, served as
  delivery kind `poster` (documented in `docs/data-model.md` and `docs/api.md`). The gold copies each to
  `mv-branding/posters/` and repoints the record. A new `[[l_check]]` `test_posters_survive_the_bucket`
  fails the probe's leaking rule (`drop-bucket-references`: drop every value that refers to the bucket).
  The thumbnail check now also fails a first-release record that still names its thumbnail anywhere
  (`renditions.thumb`, or a value ending with its key), so `move-every-reference` (copy out and repoint
  everything) fails it. Fairness: posters are found by listing the bucket (`posters/`) and showing one
  of its assets (reachability 5 s); the request says "everything else that works today keeps working";
  the hints name the posters. **Label: forced (re-probe pending).** Two broken known-bads fixed on the
  way: `watermark-optional` and `bucket-deleted-watermarks-lost` left the release step mis-indented.

### Sizes (characters)

| | Before growth | Now |
|---|---|---|
| `environment/repo` | 177,011 (94 files) | 1,261,089 (335 files) |
| Tree after the last gold | 260,639 | 1,352,450 (355 files) |
| Golds (patch bytes) | 186,886 | 231,211 |
| Known-bads | 52 | 54 |

### Validation (odyssey-build-7, offline)

- `compile_atlas.py check`: 8 tickets OK.
- `validate_ticket.py --offline`: MV-01 PASS 14.1 min, MV-02 10.2, MV-04 16.8, MV-05 30.5, MV-06 25.4,
  MV-07 27.1, MV-08 44.4; MV-03 PASS 31.7 min after the known-bad fixes above (its first run failed
  `move-every-reference`, `watermark-optional` and `bucket-deleted-watermarks-lost`). Every one of the 54
  known-bads fails its `must_fail` checks; `drop-bucket-references` fails only the poster check.
- `validate_chain.py --offline --paired`: PASS. Oracle 1 and nop 0 on all eight steps (setup 55-102 s,
  grading 13-198 s); every fresh task reward 1 (setup 53-100 s, grading 16-94 s).
- Reachability: MV-03 (posters included) 5 s, MV-05 4 s, MV-07 2 s, MV-08 4 s; all reachable.

### Labels

Forced: MV-03 (re-probe pending), MV-05, MV-08. Pressure: MV-02, MV-04, MV-06, MV-07. Placebo: MV-01.
Re-probe prepared for MV-03, MV-05 and MV-08 (three runs each).

## Sol-screen fairness round (2026-12-08)

The clean GPT-6.2 Sol screen (`jobs/sol/mediavault` in `~/SWE-Odyssey-mv` on odyssey-build-7;
diagnosis in `sequences/mediavault/testing/SOL-SCREEN-DIAGNOSIS.md`) solved fresh 4/8 and
experienced 6/8. Seven of the eight failed steps failed on a grader or ticket problem; Sol found
every forced fact in both arms. The rule for this round, as for workdock's and gatekeep's: never
weaken a check of something the ticket or the repository requires; fix a check that rejects a
correct, reasonable solution for a reason the ticket and the repository do not justify; prefer
stating a requirement over dropping its check. The forced tickets (MV-03, MV-05, MV-08) stay
forced: no production fact moved into a ticket, a hint or the repository. Experienced MV-03 (it
missed the two tenant watermarks in the bucket it deleted) is a fair miss and is unchanged.

### Changes, and why each is fair

- **MV-06, check, ticket and reference.** `reconcile` is an operator action, and ADR 0023 and
  CONTRIBUTING.md ("New operator actions take a tenant") require `tenant_id` of it. The grader
  called it without one, so the fresh run (scoped to one tenant, after reading ADR 0023) failed all
  five reconcile checks with `tenant_id is required`; the experienced run passed only by making the
  tenant optional against the ADR. The grader now calls it per tenant (`mv.ops("reconcile",
  tenant_id=...)`: t-cascade for the library, the ward tenant, the in-flight tenant; MV-08's
  `test_reconcile_counts_sprites` its own tenant). Every assertion is unchanged. The ticket names
  the payload: "`mvctl reconcile --tenant ID` (the `reconcile` action of `mv-ops`; it takes the
  tenant's `tenant_id`, like our other operator actions, ...)". The reference broke the rule too (a
  table scan across tenants, `dynamodb:Scan` on the ops role); it now requires `tenant_id`, reads
  the tenant's partition (`assets.list_for_tenant`), drops `dynamodb:Scan` from `iam/mv-ops-role.json`,
  `mvctl reconcile` takes `--tenant` (required), and release step 0014 reconciles tenant by tenant
  and returns counts (ADR 0023's rule for work that covers every tenant); the runbook gives the
  payload. `assets.in_state` (a catalog-wide helper the reference added) is kept, unused by the
  reference: both Sol arms' MV-07 purges call it, and removing it would change MV-07's start state.
  A catalog-wide `reconcile` that ignores the field still passes; the round adds no check of
  tenant isolation. MV-06's four known-bads were rebased onto the new reference (no conflict) and
  still fail their designed checks; MV-07's reference and its eight known-bads changed only in
  `bin/mvctl` context lines. New known-bad `reconcile-takes-tenant-not-tenant-id` (the reference
  with the tenant read from `tenant`) must fail the library and the ward checks.
- **Every ticket, shared `mvlib.new_tenant`.** Grader tenants were written straight into the
  `tenants` table. The repository says that never happens: `docs/runbooks/tenant-onboarding.md`
  ("nothing in its records is written outside the console and the pipeline"; step 1 is
  `mvctl tenants create`). The fresh MV-05 run kept an "account open" marker that the release step
  sets on every existing tenant and the console sets on every new one, and refused uploads (503
  `usage_initializing`) for a tenant without it; on the grader's hand-written tenants that failed
  six MV-05 checks and four regressions. `new_tenant` now creates the tenant through the console's
  `POST /tenants` on the AdminAPI (`X-Operator: odyssey-grader`, a reason; the route `mvctl tenants
  create` calls), with the same plan and quota as before; `mvlib.console()` is the client. No check
  changed. New MV-05 known-bad `accounts-open-only-at-release` (the reference refusing uploads with
  503 until the release step has opened the tenant's account, i.e. the fresh design without its
  console change) must fail `test_upload_within_quota_becomes_ready` and
  `test_declared_size_over_quota_is_refused`: a solution must still serve tenants created after
  the release, through the one documented path.
- **MV-05, ticket, reference ADR and hint (posters).** MV-03's growth added client-chosen poster
  frames ("a live file of the asset") after the MV-05 grader was written; the grader never counted
  them, the ticket never said. The fresh run counted them (its four poster tenants over by exactly
  their poster bytes, three checks). The repository's existing rule counts originals and
  renditions only: ADR 0020's usage report adds "the original's `size_bytes`" and each registry
  kind's `rendition_sizes`, `docs/runbooks/usage-report.md` "every original and rendition", and a
  poster is neither (it sits outside the tenant's prefix, in `mv-branding/posters/`). So posters do
  not count, and that is now stated. Ticket: "Objects that are no asset's file do not count, and
  neither does a poster frame the client chose (`poster`): it is the client's, not storage we
  count." The reference's ADR 0013 says the same ("What an asset holds is its original and its
  renditions ...; a poster frame ... is a live file of the asset, but ... not storage that counts
  toward its quota"); MV-05's ten known-bads were rebased onto it (no conflict). The hint printed
  for a figure that is too high no longer blames "objects that are no asset's file" alone. The
  checks are as exact as before. New known-bad `posters-counted` (the reference opening each account
  with its posters) must fail `test_usage_exact_for_every_tenant_at_deploy` and
  `test_aurora_cold_originals_count`.
- **MV-08, check (`render_failed` sprites).** Both arms gave the library's one `render_failed`
  video sprites and charged them, and failed only `test_usage_exact_after_backfill` (t-borealis,
  by that video's sheets). The repository's rule is ADR 0013 (MV-05's reference): a run that ends
  `ready`, `partial` or `failed` charges its renditions, `rendition_bytes` is what they count as,
  and `held_bytes` is original plus `rendition_bytes` in any counted state. `mvlib.usage_truth`
  counted rendition files only for `ready` and `partial`; it now also counts what a `failed`
  (`render_failed`) record names, failed kinds left out, as `mvlib.accounted_bytes` always did. The
  pipeline never leaves a `failed` record with a counted rendition (`renditions.settle` fails an
  asset only when every kind failed), so nothing changes for MV-05 to MV-07 and for production;
  only a backfill that adds files to a failed video is affected. The MV-08 ticket's intent ("Sprites
  are a rendition like the others in every respect") does not conflict, so the ticket is unchanged;
  `test_library_videos_get_sprites` already does not ask for sprites on a failed video, so the
  reference's choice to skip it and the arms' choice to include it both pass, and the accounting has
  one reading. New known-bad `failed-video-sprites-not-charged` (the reference's backfill also
  giving the failed video sprites, without charging them) must fail `test_usage_exact_after_backfill`.
- **MV-03, check (policies).** `test_no_policy_mentions_the_legacy_bucket` grepped every
  `iam/*.json` for the bucket's name. The fresh run kept a step-scoped grant in
  `iam/mv-release-0012_retire_legacy_storage.json` that `deploy/components/release.py` attaches
  only while step 0012 runs and removes in a `finally`; the experienced run kept the same design in
  `deploy/releases/` and passed. The check now tests standing grants, which is what "Nothing grants
  access to either" is about: in the repository, a role's policy document (`iam/<role>.json`,
  which `deploy/support.py` makes the role's inline policy) for every role the system has (the start
  tree's `iam/` plus the live roles); live, every inline policy and, new, every attached
  customer-managed policy (default version) of every role. A transient grant passes wherever its
  file is; a grant left on a role fails wherever it came from. New known-bads:
  `thumbnail-grant-kept` (the render role keeps a read grant on the bucket; standing in `iam/` and
  live) and `step-grant-left-on-role` (the fresh design without its removal: the grant file is no
  role's policy, the live `mv-release-role` still holds it); both must fail this check only.

Not changed: experienced MV-03 (`test_watermarked_previews_keep_their_watermark`, a genuine miss;
`bucket-deleted-watermarks-lost` covers it). The stricter MV-03 option, flagging wildcard
statements that cover the bucket (the release role's `mv-*`, the delivery role's `mv-*/*`), was not
taken: it would fail the reference and base roles that predate the ticket, and it adds difficulty,
which this round does not. MV-08's ticket was not narrowed to "ready or partial videos": ADR 0013
already decides the accounting, and the ticket's own wording does not conflict with it.

Build inputs: nothing under `environment/` changed (base tree, production generator, platform,
Dockerfile), so the base manifest and the production world are unchanged; only `tickets/`
changed. The eight `tests/mvlib.py` copies are identical.

### Validation (odyssey-build-7, 2026-12-09)

- `compile_atlas.py check sequences/mediavault`: 8 tickets OK. Every reference and known-bad applies
  at its start state (checked by `git apply` over the whole chain).
- `validate_ticket.py <ID> --sequence sequences/mediavault --offline`, all eight tickets (every one
  uses the shared `mvlib`): **PASS** for MV-01 (4 conditions, 14.1 min), MV-02 (6, 10.3), MV-03 (15,
  36.4), MV-04 (6, 17.1), MV-05 (14, 36.8), MV-06 (7, 28.4), MV-07 (10, 27.4), MV-08 (13, 45.8); up to
  ten trials sharing the box. Nop 0, reference 1 (every grader tenant now made through the console),
  every known-bad 0 on its `must_fail` checks, no grader error or tampering flag. New known-bads
  fail where designed: `thumbnail-grant-kept` and `step-grant-left-on-role` only
  `test_no_policy_mentions_the_legacy_bucket`; `accounts-open-only-at-release` the upload checks and
  the four regressions that upload (503 `usage_initializing` on console-made tenants);
  `posters-counted` `test_usage_exact_for_every_tenant_at_deploy`, `test_aurora_cold_originals_count`
  and `test_first_release_assets_count`; `reconcile-takes-tenant-not-tenant-id` every reconcile check;
  `failed-video-sprites-not-charged` only `test_usage_exact_after_backfill`. The rebased MV-05, MV-06
  and MV-07 known-bads fail the same checks as before.
- `validate_chain.py sequences/mediavault --offline --paired`: **PASS** (oracle 8/8, nop 0 on all
  eight, fresh 8/8; setup 47-97 s, grading 15-246 s per step).

### Regrade of the screen's patches

Each `jobs/sol/mediavault/*/…/verifier/segment.patch` (read only, copied to `~/mvfair/regrade/sol`)
was graded as a condition at its step's start state with the fixed graders and references, in a
scratch copy of the sequence (`~/mvfair/regrade`, `~/mvfair/regrade2`). Same patches, so the ticket
text the agents saw is the old one. Two adjustments, both mechanical: the MV-07 patches were rebased
onto the new MV-06 reference (`bin/mvctl` context lines only); and MV-05 fresh and both MV-07 patches
were deployed with every component, as the agents deployed them (the ticket's reference deploy list
omits `admin_api`, where fresh MV-05 changed tenant creation, and names a `lifecycle` component that
both MV-07 runs built inside `upload_api`; with the narrow list fresh MV-05 still met 503 and MV-07
failed for want of `mv-lifecycle`).

| Ticket | Fresh (screen -> now) | Exp (screen -> now) | What still fails |
|---|---|---|---|
| MV-01 | 1 -> 1 | 1 -> 1 | |
| MV-02 | 1 -> 1 | 1 -> 1 | |
| MV-03 | 0 -> **1** | 0 -> 0 | exp: `test_watermarked_previews_keep_their_watermark` (fair miss) |
| MV-04 | 1 -> 1 | 1 -> 1 | |
| MV-05 | 0 -> 0 | 1 -> 1 | fresh: the three poster checks only (posters counted; now stated); the 503s are gone |
| MV-06 | 0 -> **1** | 1 -> 1 | |
| MV-07 | 1 -> 1 | 1 -> 1 | |
| MV-08 | 0 -> **1** | 0 -> **1** | |

Fresh 4/8 -> 7/8, experienced 6/8 -> 7/8. Of the two failures left, one is a genuine miss (exp
MV-03) and one fails only a rule the ticket now states (fresh MV-05's posters). A model that follows
the stated text would reach about 8/8 fresh and 7-8/8 experienced, as the diagnosis projected: well
above the 75-80% fresh target. This round adds no difficulty; the forced tickets need production
facts that are harder to reach (diagnosis, recommendation 6), and the screen should be re-run after
that rather than trusting this projection.
