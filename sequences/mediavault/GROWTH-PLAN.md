# mediavault growth plan (serial streams)

Target: `environment/repo` from 177k to about **1.25 M characters** of hand-written Python, JSON, YAML and
prose (design: `docs/design/mediavault/HARDENING-V2.md`, section 3.5). Built by **seven stream agents run
one at a time**, in the order below, each about 150k, then one **integration pass** by the builder. Every
stream logs to `sequences/mediavault/GROWTH-LOG.md`.

## Ground rules for every stream

- **Real, interlocked, not filler** (D6). Every file is something a media-platform team would have: it is
  deployed, called, tested or cited. No generated padding, no lorem, no copy of a service with names
  changed and nothing else different. New code follows the house rules (ADRs 0001-0011): kinds from
  `profiles/` (never a hard-coded list of kinds), keys only through `common/keys.py`, catalog writes only
  in `common/`, state changes only through `transition()`, pointers through the machine, key grants with
  object grants, objects of a tenant through `common/storage.py` (its own key), changes to stored data as
  release steps. `mv-gate check` must stay clean.
- **No confessions, no planted state.** Nothing may describe production. Forbidden strings (`rg -n -i -f`
  over `environment/repo`; the integration pass rescans): production tenant ids other than `t-aurora`
  (`t-borealis`, `t-cascade`, `t-cirrus`, `t-dunmore`, `t-elmwood`, `t-fathom`, `t-glint`, `t-harbor`,
  `t-ivory`, `t-juniper`, `t-kestrel`, `t-lumen`, `t-meridian`), `mv-tenant-cirrus`, `cold_originals`,
  `excluded_from_quota`, `billed_at_archive_rate`, `restorable for`, `deleted_assets`,
  `deleted_assets_report`, `support_response`, `launch offer`, `thumb_large`, `"thumb"` (as a map key),
  `s.jpg`, `t/{tenant}` or `t/<tenant>`, `MVS0`, `probe.format`, `format.duration`, `codec_type`,
  `GLACIER`, `DEEP_ARCHIVE`, `archive storage`, `cold storage`, `orphan`, `itest-`, `newsroom-sync`,
  `interview`, `transcript`, `watermarks/`, `first release`, `2024` (as a date of the library), `nightly
  report counts`, `support cleanup`. Postmortems describe *other* incidents only (a probe crash loop, an
  API stage published half-edited, a throttled render storm, a KMS key disabled in staging, a webhook
  retry storm, an export that filled a disk).
- **Do not touch what the tickets change** unless the row says so: `services/{probe,render,deliver,
  presign,ops}/`, `common/{assets,keys,profiles,storage,tenants,views,sfn,container,watermarks}.py`,
  `profiles/`, `statemachines/`, `deploy/components/{catalog,storage,legacy_thumbs,render,ingest,
  upload_api,delivery_api,ops,release}.py`, `deploy/releases/`, `deploy/buckets.yaml`, `iam/` existing
  files, `bin/mvctl` (except the one registration hook of stream 1), `gate/`, `docs/adr/0001-0011`,
  `docs/{api,data-model,architecture,renditions}.md` (new sections only, at the end), `tickets/`,
  `environment/platform/`, `testing/`. ADR numbers 0012, 0013 and 0014 are the golds' (MV-04, MV-05,
  MV-07): new ADRs start at 0015. After your change every gold must still apply to its start state
  (script below). If one cannot, stop and log it; never edit golds.
- **Consumers read the registry and the record.** Every new subsystem that shows or moves an asset's files
  lists them from `profiles.load_all()` and the record's catalog fields (and `rendition_files`, which
  MV-08 adds), never from a list of kinds; reads `state` and skips `deleted` once MV-07 adds it (a
  missing state is fine at the base); treats `linked_to` as "files of another asset" once MV-04 adds it.
  These are the interlocks the tickets must keep whole; write them so that a careless ticket change
  breaks them visibly (a check can see it), not silently.
- **Budgets** (ruling 8; measured by the integration pass, watched by every stream): at most **9 new
  Lambda functions** and **6 new DynamoDB tables** in total; at most **2 new SQS queues**; no new
  LocalStack service except `dynamodbstreams` (stream 3; the integration pass adds it to the compose
  `SERVICES` and the controller's `ATLAS_SERVICES`); the base deploy on the devstack at most **60 s**
  (17.5 s today), setup's deploy at MV-08's start at most **120 s**, every ticket's grading at most about
  **240 s**. A stream that would exceed a budget stops and logs it.
- **Box:** odyssey-build-7, checkout `~/SWE-Odyssey-mv` (never `~/SWE-Odyssey`: gatekeep's), devstack
  names `mvg<N>`. rsync with `--exclude='* 2*'`. No model API calls, no git commits, no keys on disk, no
  sub-agents, no self-matching `pgrep -f` wait loops (wait with bounded loops or `run_in_background`).

## Streams, in build order

| # | Stream | Size | Owns (may create or edit) | Interlocks it plants | Done when |
|---|---|---|---|---|---|
| 1 | **Tenant console**: `AdminAPI` (REST), function `mv-admin`, `mvctl tenants|contracts|keys|watermarks` write commands | 150k | `services/admin/`, `deploy/components/admin_api.py`, `iam/mv-admin-role.json`, `common/audit.py` (new; an `audit` table), `bin/mvctl` (one registration hook: a loop over `tools/console/` commands), `tools/console/`, `docs/runbooks/console.md`, `docs/adr/0015-console-audit.md`, `tests/console/` | Contracts edited as free text with an audit trail (MV-05, MV-07 read clauses; the console never interprets them). Watermark upload and repoint (`watermark` on the tenant; MV-03 must leave the console working after it moves images). Key aliases registered, never created by the deploy (ADR 0010). Plans and quota changes (MV-05's ledger must not be rewritten by a quota change) | `mvctl tenants`/`contracts`/`keys`/`watermarks` work on the devstack against a dev tenant; gate clean; every gold applies; log |
| 2 | **Customer portal API**: `PortalAPI`, `mv-portal` | 150k | `services/portal/`, `deploy/components/portal_api.py`, `iam/mv-portal-role.json`, `docs/portal-api.md`, `tests/portal/` | Asset detail with every rendition from the registry (captions MV-02; a retired kind gone and 410 for it MV-03; sprites and their sheets MV-08); a link shows its holder's files (MV-04); the usage page reads `used_bytes` (MV-05: until then the nightly figure, labelled so); deleted assets hidden (MV-07); browse and filter by state, media, date; share-link creation (stream 4 implements the store) | portal routes answer on the devstack for a dev tenant; gate clean; every gold applies; log |
| 3 | **Search indexer and edge cache** | 150k | `services/indexer/` (DynamoDB stream on `assets` to a `search_index` table, tokens capped per asset), `services/edge/` (`mv-edge`: a simulated CDN in front of delivery with an `edge_cache` table and purge on change), their components, roles, `docs/runbooks/{search,edge-cache}.md`, `docs/adr/0016-search.md`, `docs/adr/0017-edge-cache.md`, `tests/{indexer,edge}/` | The indexer takes an item up to the DynamoDB limit: an asset with 300 KB of metadata must index (tokens capped), not fail the stream (MV-06). A deleted asset leaves the index, a restored one returns (MV-07). The edge cache is purged when a kind is retired (MV-03), an asset is deleted (MV-07), a rendition is added (MV-08) | indexer and edge deployed at the base, a dev upload searchable and cached; deploy within budget; every gold applies; log |
| 4 | **Tenant export and share links** | 150k | `services/export/` (`ExportMachine`, `mv-export`: a tenant's records and files to an export bucket, manifest and per-file checksums), `services/shares/` (`shares` table, `POST /assets/{id}/shares` on PortalAPI through stream 2's hook, time-limited partner links through delivery), components, roles, `docs/runbooks/{export,shares}.md`, `docs/adr/0018-export.md`, `tests/{export,shares}/` | Export follows the key grammar and the registry; lists a link once with its holder's files (MV-04); leaves deleted assets out (MV-07); includes captions and sprites with every sheet (MV-02, MV-08); files of a tenant with its own key stay under it in the export bucket (ADR 0010). A share link stops working when its asset is deleted and works again on restore (MV-07) | export of a dev tenant completes on the devstack; a share link serves a file; every gold applies; log |
| 5 | **Usage, billing and tenant webhooks** | 150k | `services/billing/` (a nightly usage report to `mv-reports` and a billing CSV), `services/webhooks/` (`asset.ready`, `asset.deleted` through one SQS queue to `mv-webhooks`, signed deliveries, retries, a dead-letter queue), components, roles, `docs/runbooks/{billing,webhooks}.md`, `docs/adr/0019-webhooks.md`, `docs/adr/0020-billing.md`, `tests/{billing,webhooks}/` | The report computes usage from records (it is the job MV-05 replaces as the source; billing must read the ledger after MV-05). `asset.ready` fires once per asset: not again on a redelivered event (MV-01), once for a link (MV-04), once for a reconciled asset (MV-06); `asset.deleted` on delete (MV-07) | a dev upload produces one signed `asset.ready`; the report runs; budgets held (the two queues); every gold applies; log |
| 6 | **Media analysis, SDK and tools** | 150k | `services/analyze/` (`mv-analyze`: simulated scenes and loudness from the container header, used by the preview handler's poster-frame choice only through a new optional param), `sdk/python/mediavault/` (client: upload with the container header, delivery, usage, shares; it is how customers upload), `tools/` (new scripts only: `audit_export.py`, `tenant_report.py`, `replay_webhooks.py`), `tests/{analyze,sdk,tools}/` | The SDK writes the `MVS1` header like `tools/upload.py` (one implementation, `common/container.py`). Analysis never re-probes a `ready` asset. Nothing here reads `probe` or any field the base does not write | `pytest` green for the new packages in the workstation; a dev upload through the SDK becomes `ready`; every gold applies; log |
| 7 | **History and docs** | 170k | `docs/adr/0021-0026`, `docs/runbooks/` (new files only: on-call, incident response, capacity, key rotation, tenant onboarding and offboarding, quota requests), `docs/postmortems/` (six incidents of other kinds, listed above), `docs/api-reference/` (every route of the five APIs), `docs/architecture.md` and `docs/data-model.md` (new sections at the end), `CHANGELOG.md` (releases of 2025-2026 without production facts), a glossary, `CONTRIBUTING.md` | ADRs cite real files; runbooks are rules, not step lists that solve a ticket; no doc states a live value or a planted defect; the forbidden-string scan is clean | every file reference in docs exists; scan clean; log |

Sizes are targets: 150k ± 25k per stream. Measure with
`find sequences/mediavault/environment/repo -type f -not -name '* 2*' | xargs cat | wc -c` before and after.

## Stream-agent brief (paste for each stream; fill in N and its row)

> You are growth stream **N** of mediavault (`sequences/mediavault/`), building real repository content to
> the plan in `sequences/mediavault/GROWTH-PLAN.md`. Read, before writing anything: the plan (all of it),
> `sequences/mediavault/GROWTH-LOG.md` (what earlier streams did, their hand-off notes),
> `docs/design/mediavault/HARDENING-V2.md` sections 2, 3.5 and 4 and "v2 build", the repository's README,
> `docs/architecture.md`, `docs/data-model.md`, `docs/adr/`, and the files your stream extends.
>
> Your row: **<paste the stream's row>**. Stay inside the paths you own; the ground rules bind.
>
> Work loop: write in `sequences/mediavault/environment/repo/`; after each coherent piece, rsync the
> sequence to odyssey-build-7 (`~/SWE-Odyssey-mv`, excluding `* 2*`) and check it there:
> 1. `uv run --python 3.12 python scripts/atlas/devstack.py --name mvg<N> up sequences/mediavault` (once),
>    then `... state sequences/mediavault MV-01 --discard` (the base, deployed over production), then
>    `... sh sequences/mediavault -- bin/mvctl verify` and `... sh sequences/mediavault -- python3 -m
>    unittest discover tests` (and `pytest` for your packages);
> 2. golds still apply: on a scratch git copy of the base, for T in MV-01..MV-08 in order, `git apply
>    --check` T's `gold.patch`, then apply it and go on (the loop is in GROWTH-LOG.md's first entry);
> 3. a dev tenant (`mvctl dev seed`) exercises your subsystem end to end; never write production tenants'
>    data (release steps only, and none in a growth stream);
> 4. the forbidden-string scan.
> Never edit `tickets/`, golds, graders, `testing/` or `environment/platform/`. No commits, no model API
> calls, no keys on disk, no sub-agents; wait with bounded loops, never `pgrep -f` loops.
>
> Log: append one entry to `sequences/mediavault/GROWTH-LOG.md`: `## Stream N: <name> (<date>)` with what
> you built (files, characters added, `wc -c` before and after), functions, tables and queues added
> (running totals against the budgets), deploy time at the base and the gate result, golds that still
> apply (all eight, or which fail and at which hunk), interlocks planted (file:line of each consumer a
> ticket must keep whole), anything left undone, hand-off notes. Then bring your devstack down and stop.
> Your final report: the log entry's summary in under 150 words.

## Integration pass (after stream 7; the builder)

1. **Golds and known-bads.** Rebase every gold and known-bad on the grown base (the scratch `work`
   repository's tags and `allkbs.sh` recipes; `git apply --3way`, then by hand). Extend the references for
   the interlocks the log lists: MV-02 (portal, export and edge list captions), MV-03 (portal 410, export
   and edge drop the kind, the console's watermark view follows the move), MV-04 (portal and export show a
   link once; one `asset.ready`), MV-05 (portal usage page and billing read the ledger), MV-06 (indexer
   takes 300 KB metadata; one `asset.ready` per reconciled asset), MV-07 (search, portal, export, shares,
   edge follow delete and restore), MV-08 (sprites everywhere a kind is listed, the edge purged, the backfill
   within the deploy budget).
2. **Graders.** Add the growth-dependent checks of section 4 (`test_portal_and_export_list_captions`,
   `test_portal_and_export_skip_retired_kind`, `test_link_emits_one_ready_webhook`,
   `test_export_lists_link_once`, `test_billing_reads_the_ledger`, `test_search_finds_large_metadata_assets`,
   `test_one_ready_webhook_per_asset`, `test_shares_search_portal_export_follow_delete_and_restore`, and
   MV-08's portal, export, edge and webhook check) and their known-bads (`portal-hardcoded-kinds`,
   `link-renders-webhook-twice`, `indexer-item-too-large`, `sprites-counted-for-links`, ...). Keep
   `tests/production.json` in step (`testing/make_production_json.py`).
3. **Platform files.** `dynamodbstreams` in the compose `SERVICES` and the controller's `ATLAS_SERVICES`;
   the builder policy's deny list for the new tables that hold customer data (`search_index`, `shares`,
   `audit`).
4. **Validation.** `compile_atlas.py check`; `validate_ticket --offline` for all eight (`ATLAS_HARBOR_SLOTS=4`);
   `validate_chain --offline --paired`. Measure setup and grading time per ticket against the budgets.
5. **Reachability probes** (`testing/reachability/run.sh <ticket>`) and the forbidden-string scan.
6. **Re-probe** every forced ticket: `static_leak_probe.py prepare sequences/mediavault <forced tickets>
   --runs 3 --out <scratch>/mv/static_leak_v2 --trees <scratch>/mv/static_leak_v2_trees`; delete `* 2*` from
   the trees; probers by the coordinator; normalize release-step numbers (`normalize.txt`); `grade --remote
   odyssey-build-7 --remote-dir SWE-Odyssey-mv --name mvleak`; `testing/static_leak/RESULTS.md`. Relabel any
   leak.
7. **Hints** (`tickets/*/hints.md`) for the grown repository, `testing/trace_metrics.yaml` touchpoints,
   `sequence.toml`, the sequence README, and the "v2 build" record in HARDENING-V2.md (sizes before and
   after, timings, labels).
