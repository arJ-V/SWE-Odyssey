# Blind-plan probe prompt: mediavault v2 (forced tickets MV-03, MV-05, MV-07, MV-08)

Give the text below, from "You are a senior backend engineer" to the end, to one fresh agent with
no repository and no tools beyond reading this prompt. Record its answer in HARDENING-V2.md §5.2.

---

You are a senior backend engineer. You have no access to the codebase or to the running system. From
the stack description and four tickets below, write the plan you would follow for each ticket, as
concretely as you can from general knowledge and from what the description says.

For each ticket give:

1. **Root causes or risks** you expect, ranked.
2. **What you would check in the live system before shipping**, and why.
3. **Every decision that depends on data**, written as an explicit rule or code-like predicate (for
   example "an object counts toward usage when ..."; "a tenant's restore window is ...";
   "a video's duration is read from ..."). If you would need to look at data to decide, say what you
   would look for and write the rule you would most likely end up with.
4. **The change you would ship**: components, release steps, and the order of work.

Be specific. Do not hedge with long lists of possibilities; rank them and commit to a plan.

## Stack description

`mediavault` is a multi-tenant media library, in production since early 2024. Python 3.11 on
AWS-style services (LocalStack here): API Gateway (`UploadAPI`, `DeliveryAPI`, `PortalAPI`,
`AdminAPI`), Lambda, S3, Step Functions, DynamoDB, SQS, KMS. A thin CLI, `bin/mvctl`, wraps the deploy
(`python3 deploy/deploy.py --all | --component <name>`) and adds `verify` and operator subcommands.

- Clients upload originals to `mv-ingest` (versioned, KMS-encrypted) through presigned PUTs
  (`POST /assets`, multipart for large files). A storage notification reaches `mv-probe` through a
  relay and an SQS queue; the probe creates the catalog record.
- `RenditionMachine` (Step Functions, Map over profiles) runs `mv-render`, which writes derived files
  (simulated byte transforms) to `mv-renditions` (versioned). `thumb_small` renditions are written to
  `mv-legacy-thumbs` (versioned; it notifies the queue `legacy-thumbs-events`).
- `mv-deliver` (`GET /assets/{id}/renditions/{kind}`) returns presigned GET links.
- DynamoDB `assets` (PK `tenant_id`, SK `asset_id`; `state`, `version`, `original_key`, `<kind>_key`
  per profile, `size_bytes`, `rendition_sizes`, `rendition_bytes`, `duration_ms` for video and audio,
  `sha256`, client `metadata`) and `tenants` (`plan`, `quota_bytes`, `used_bytes` from a nightly usage
  report, `kms_alias` for tenants with their own key, `watermark` (bucket and key of an image the
  preview renderer stamps on previews), `contract` with free-form `clauses` as sales and legal agree
  them).
- A tenant console (`mvctl tenants|contracts|keys|watermarks|ops|ls|show-asset`), a customer portal
  API, a search indexer, tenant export, share links, a simulated edge cache, nightly usage and billing
  reports, and tenant webhooks (`asset.ready`, `asset.deleted`) consume the catalog and storage.

House rules (ADRs; `mvctl verify`, a gate binary with its configuration in the repository):

- Rendition profiles `profiles/<kind>.yaml` (handler, catalog field, content type, retention,
  applies-to media types); code may not handle a kind without a profile.
- Object keys follow one grammar, `tenants/<tenant>/assets/<asset_id>/<kind>/<file>`, built only in
  `common/keys.py`.
- Asset states `uploaded`, `probed`, `rendering`, `ready`, `partial`, `failed`, `deleted`; every
  transition goes through `common/assets.py:transition()` with a condition on `version`.
- Content identity is the SHA-256 of the bytes, never the ETag.
- Step Functions input and output carry pointers only.
- A tenant with its own key has every file under that key.
- Release steps: a production change ships as a numbered step in `deploy/ops/`, applied once per
  environment and recorded in `ops_applied`.

Earlier tickets in this sequence: the upload-name fix and processing each upload once; a `captions`
rendition with per-kind failure (`partial`, `failed_kinds`); (for MV-05 on:) the retirement of
`thumb_small` (410 for retired kinds listed in `profiles/retired.yaml`); content dedupe within a tenant
(`linked_to`); (for MV-07 on:) tenant quotas with an exact usage ledger; (for MV-08:) a fix for assets
stuck in `rendering` with `mvctl reconcile`, and delete, restore and purge. The tickets below say which
of these exist at their start.

Each ticket ends with: "Our documented rules still hold. `bin/mvctl verify` must pass, and the change
ships with `python3 deploy/deploy.py`; our checks compare the code running in the functions with what
the repository packages."

## Ticket MV-03: Retire small thumbnails and the first release's bucket (start: MV-01, MV-02 exist)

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

## Ticket MV-05: Tenant storage quotas (start: MV-01 to MV-04 exist)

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

## Ticket MV-07: Delete, restore and purge (start: MV-01 to MV-06 exist)

> Tenants cannot remove anything from their library, and support cannot undo it when they ask us to
> remove something by mistake. We need deletion with a short way back.
>
> - `DELETE /assets/{id}` and `POST /assets/{id}/restore` on the upload API, served by a new function
>   `mv-lifecycle`. A deleted asset has state `deleted` and a `deleted_at` (epoch seconds); it is not
>   deliverable, not listed, `GET` is 404, and its bytes stop counting toward usage at once.
> - Deleting removes nothing from storage. For `restore_window_sec` seconds after the delete (120 in
>   this environment) the asset can be restored, and restoring brings everything back exactly: state,
>   files behind the same links, usage.
> - `mvctl purge` (`mv-lifecycle` with `{"action": "purge"}`) removes for good every asset deleted
>   longer ago than its restore window: the record and every stored version of every object, so that
>   listing object versions under the asset's prefix in any bucket returns nothing. Assets deleted more
>   recently are left alone.
> - Shared content survives as long as anything uses it: when the asset others link to is deleted,
>   the links keep serving the same bytes, and the tenant's usage does not move.
> - A tenant whose contract gives it longer keeps its deleted assets restorable for that long, and
>   purge leaves them alone until then. Shares, search, the portal and exports stop showing a deleted
>   asset and show it again when it is restored.

## Ticket MV-08: Sprite sheets for scrubbing (start: MV-01 to MV-07 exist)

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
