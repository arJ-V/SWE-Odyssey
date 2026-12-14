# PortalAPI: the customer portal's API

The portal is where customers look at their library: browse it, open an asset, see what renditions
it has and how far an upload has got, and check their storage against their quota. PortalAPI is the
API behind it (function `mv-portal`, component `deploy/components/portal_api.py`). It is a tenant
API like UploadAPI and DeliveryAPI (docs/api.md) and follows the same conventions; where this page is
silent, that page holds.

PortalAPI reads. It never changes an asset, a tenant or a file, and its role can only read the
catalog and the tenant table (`iam/mv-portal-role.json`). Uploads go through UploadAPI, download links
come from DeliveryAPI, and features that customers reach through the portal but that change things
are added to the API as routes of their own functions ("Routes added by other components", below).

## Conventions

**Tenant.** Every request carries the caller's tenant in `X-Tenant-Id`. Without it the answer is
`401 tenant_required`; for a tenant that does not exist, `404 unknown_tenant`. A request sees that
tenant's assets and nothing else.

**What the portal shows.** Every asset of the tenant except those in state `deleted`
(docs/adr/0003-asset-states.md). A deleted asset is left out of every listing, count and facet, and
a request that names it answers `404 not_found`, exactly like an id that never existed or another
tenant's id: the answer never tells a client that an id exists somewhere it cannot see. An asset
that leaves `deleted` is shown again from that moment. The rule is `services/portal/visibility.py`.

**Files.** What files an asset has is read from its catalog record and the kinds in `profiles/`
(docs/adr/0001-rendition-profiles.md), in one place, `services/portal/files.py`. A rendition kind
is listed for an asset when the record sets the kind's `catalog_field`. The original is listed when
the record names one. The portal never shows an object key, a bucket or anything else about where a
file is stored, and never asks storage whether a file exists: the record is the authority, as it is
for the delivery API.

**Kinds.** The portal names no kind in its code. A kind added to `profiles/` appears in every
answer that lists kinds or files, with its content type and file name, when the function is
deployed with it; a kind whose profile is removed disappears from them. A kind listed in
`profiles/retired.yaml` is answered `410 gone`, as by the delivery API.

**Errors.** `{"error": "<code>", "message": "<text>"}` with the status below. Clients branch on the
code; the message is for people and may change.

| Status | Code | When |
|---|---|---|
| 400 | `bad_query` | A query parameter the route does not take, or a value it cannot use; the message names the parameter |
| 400 | `bad_cursor` | A `cursor` that this listing did not hand out (another sort, order or set of filters, or not a cursor at all) |
| 400 | `bad_request` | A body that is not JSON, or not the fields the route takes |
| 401 | `tenant_required` | No `X-Tenant-Id` |
| 404 | `unknown_tenant` | No such tenant |
| 404 | `not_found` | No such asset for this tenant, or one the portal does not show |
| 404 | `unknown_kind` | A rendition kind no profile declares |
| 404 | `rendition_not_found` | The asset has no file of that kind |
| 404 | `no_route` | The function was called for a route it does not answer |
| 410 | `gone` | A retired rendition kind |
| 500 | `internal` | A fault of ours; the message carries the request id to quote |

A route that is not published on the stage answers API Gateway's
`403 {"message": "Missing Authentication Token"}` (docs/adr/0008-api-publishing.md).

**Query parameters.** Each route takes the parameters listed for it and refuses any other with
`400 bad_query`: a misspelt filter is an error, not an unfiltered answer. A parameter that takes
several values may be repeated (`?state=ready&state=partial`) or given once with commas
(`?state=ready,partial`); both mean "any of these".

**Times.** The catalog keeps epoch seconds. Answers carry each time twice: the number under the
record's name (`created_at`) and its ISO 8601 text in UTC under the same name without `_at`
(`created`: `"2026-05-01T14:30:00Z"`). In a request, a time may be a date (`2026-05-01`, midnight
UTC), a moment (`2026-05-01T14:30:00Z`, or with an offset, `2026-05-01T16:30:00+02:00`) or epoch
seconds. A date without an offset is UTC; the portal does not know the caller's time zone.

**Caching.** Every answer is `Cache-Control: private, no-store`: it describes the caller's library
at the moment of the request. Answers also carry `X-Request-Id`.

**Paging.** Listings come in pages of `limit` entries (default 50, at most 200). A page that is not
the last ends with `next_cursor`; pass it back as `cursor`, with the same sort, order and filters,
for the next page. A cursor names the last entry of its page, not an offset, so pages do not repeat
or skip entries when assets arrive or change between requests. A cursor is opaque: use it exactly as
it was returned, and only for the listing it came from (`400 bad_cursor` otherwise).

## Routes

| Route | What |
|---|---|
| `GET /assets` | Browse: filter, sort, page, facets |
| `GET /activity` | What changed lately |
| `GET /assets/{id}` | One asset in full |
| `GET /assets/{id}/status` | Where an upload is |
| `GET /assets/{id}/renditions` | The asset's files |
| `GET /assets/{id}/renditions/{kind}` | One of them |
| `POST /assets/lookup` | Summaries of several assets by id |
| `GET /tenant` | The tenant's name, plan and quota |
| `GET /usage` | Storage used against the quota, and the library in counts |
| `GET /kinds` | The rendition kinds in service, and the retired ones |

### The asset summary

Listings show each asset as a summary:

```json
{"asset_id": "ast-0c1d2e3f405162738495", "state": "ready", "status": "ready", "version": 3,
 "original_name": "harbour-dawn.mov", "content_type": "video/quicktime", "media_type": "video",
 "size_bytes": 20016, "duration_ms": 30000, "frame_width": 1280, "frame_height": 720,
 "created_at": 1777646400, "created": "2026-05-01T14:40:00Z",
 "updated_at": 1777646405, "updated": "2026-05-01T14:40:05Z",
 "renditions": ["preview", "waveform"]}
```

- `state` is the asset's state (docs/adr/0003-asset-states.md); clients branch on it.
- `status` is a word for people: `awaiting_upload` (registered, no bytes yet), `processing`
  (`probed`, `rendering`), `ready`, `partially_ready` (`partial`: usable, one or more renditions
  missing) and `failed`. A state without a word of its own is shown as itself.
- `renditions` lists the kinds of the asset's renditions (see "Files" above), sorted.
- An attribute the record does not have is left out: an upload not yet inspected has no
  `size_bytes`, `media_type` or `duration_ms`; an image has no `duration_ms`.
- A failed asset has `failure`: `{"reason": "<failure_reason>", "message": "<a sentence>"}`. The
  reason is the record's code (docs/data-model.md); the sentence says what the customer can do. A
  reason the portal has no sentence for gets a general one, and the code is still shown.

### `GET /assets`

The tenant's library, filtered, sorted and paged, with facets.

| Parameter | Meaning |
|---|---|
| `state` | Any of these states (every state the portal shows; not `deleted`) |
| `media` | Any of these media types: `video`, `image`, `audio` |
| `created_from`, `created_to` | Created at or after `created_from`, and before `created_to` (a time; see "Times") |
| `updated_from` | Changed at or after this time (an asset never changed counts its creation) |
| `name` | The original's name contains this text, ignoring case (at most 255 characters) |
| `has` | Has a rendition of each of these kinds (kinds in service; a retired or unknown kind is `400 bad_query`) |
| `sort` | `created` (default), `updated`, `name` or `size` (the original's) |
| `order` | `desc` (default) or `asc` |
| `limit` | Entries per page, 1 to 200 (default 50) |
| `cursor` | The `next_cursor` of the previous page |
| `facets` | `false` to leave the facets out (default `true`) |

Entries are sorted by the sort value and then by asset id, so the order is the same on every
request. An asset without a value for the sort (no `size_bytes` yet, say) comes after every asset
that has one, in either order.

```json
{"tenant_id": "t-example", "assets": [<summary>, ...], "count": 50, "total": 212,
 "sort": "created", "order": "desc", "filters": {"media": ["video"]},
 "next_cursor": "eyJ2IjoxLCJzIjoiY3JlYXRlZCIs...",
 "facets": {"state": {"ready": 198, "partial": 3, "failed": 2, "rendering": 9},
            "media_type": {"video": 212, "image": 87, "audio": 19},
            "renditions": {"preview": 210, "waveform": 207}}}
```

`count` is the entries on this page and `total` all entries that match. `filters` echoes the filters
as the portal understood them (times as epoch seconds). Each facet counts the matching assets by one
property **with every filter applied except its own**: with `media=video`, `facets.media_type` still
counts images and audio, so a client can show how many each choice would find.

The UploadAPI's `GET /assets` (docs/api.md) lists a tenant's assets too: every one, oldest first, for
integrations. The portal's listing is the one people use.

### `GET /activity`

The assets that changed since a moment, the most recent change first. A change is a move from one
state to another (the record's `updated_at`); an asset that never moved counts its creation.

| Parameter | Meaning |
|---|---|
| `since` | A time; default seven days before the request, at most 90 days back |
| `limit`, `cursor` | As for `GET /assets` |

The answer is a listing as for `GET /assets` (sorted by `updated`, `desc`, without facets) plus
`since` and `since_time`. Later pages of a listing that began without `since` continue from the
moment its first page used, not from seven days before the later request.

### `GET /assets/{id}`

One asset in full: its summary and

| Field | Meaning |
|---|---|
| `files` | The original, then every rendition, each as a file entry (below) |
| `deliverable` | Whether the delivery API hands out links for it now (`ready` or `partial`) |
| `timeline` | The steps the asset passed, in order, each `{"step", "at", "time"}`: `registered`, `inspected`, `rendered` |
| `probed_at`, `rendered_at` | With their ISO texts, when the record has them |
| `declared_size_bytes` | The `size_bytes` the client declared when it registered the upload, when it did |
| `sha256` | The original's content identity (docs/adr/0004-content-identity.md), when recorded |
| `metadata` | The client's metadata, exactly as it was sent |

| Parameter | Meaning |
|---|---|
| `metadata` | `false` to leave the metadata out; the answer then has `metadata_keys`, how many entries it has |

Metadata has no size limit of ours; a client that only needs the files asks without it.

### File entries

`files` in the asset view, and the renditions routes, describe each file the same way:

```json
{"kind": "preview", "role": "rendition", "content_type": "image/webp", "size_bytes": 4100,
 "filename": "preview.webp",
 "delivery": {"api": "DeliveryAPI", "path": "/assets/ast-0c1d2e3f405162738495/renditions/preview"}}
```

- `kind` is the rendition kind, or `original`; `role` is `original` or `rendition`.
- `content_type` is the type the file is delivered with: the client's for the original, the
  profile's for a rendition.
- `size_bytes` is the size the record holds for the file, when it holds one.
- `filename` is the client's name for the original and the profile's file name for a rendition.
- `delivery` names the DeliveryAPI route that hands out a time-limited link to the file. Call it with
  the same `X-Tenant-Id` (docs/api.md). The portal does not hand out links itself.

### `GET /assets/{id}/status`

What a client polls after an upload. Small and cheap: it does not read the metadata.

```json
{"asset_id": "ast-...", "state": "rendering", "status": "processing", "version": 2,
 "finished": false, "deliverable": false, "renditions": ["preview"], "pending": ["waveform"]}
```

`finished` is true once the pipeline has stopped working on the asset (any state but `uploaded`,
`probed` and `rendering`). While it has not, `pending` lists the kinds that apply to the asset's
media type (their profiles' `applies_to`) and that the asset does not have yet. Before the upload
is inspected the media type is not known and nothing is pending. A finished asset has no `pending`,
whatever it has: what a finished asset lacks is said by its state (`partial`) and its `failure`.

Poll with a growing interval (one second, then two, then five); an upload of a few megabytes is
usually finished within seconds.

### `GET /assets/{id}/renditions`

`{"asset_id", "state", "deliverable", "files": [<file entry>, ...]}`: the original, then the
renditions, as in the asset view.

### `GET /assets/{id}/renditions/{kind}`

One file entry, with `asset_id`, `state` and `deliverable`. `kind` is a rendition kind or `original`.
Errors: `404 not_found`, `404 unknown_kind`, `410 gone` (a retired kind), `404 rendition_not_found`
(the asset has no file of that kind). The answer describes the file; DeliveryAPI's route of the same
path hands out the link.

### `POST /assets/lookup`

Summaries of several assets at once, for a selection or a customer's own list.

```json
{"asset_ids": ["ast-...", "ast-..."]}
```

At most 100 ids. The answer has a summary for each id the portal shows, in the order asked
(duplicates once), and lists the rest under `not_found`, without saying why:

```json
{"tenant_id": "t-example", "assets": [<summary>, ...], "not_found": ["ast-..."]}
```

Nothing is written; the route is a POST because a list of ids does not fit a query string.

### `GET /tenant`

What the customer bought: `{"tenant_id", "name", "plan", "quota_bytes", "created_at", "created"}`.
The rest of the tenant record (its contract, its own key, its watermark) belongs to account
management and the tenant console (docs/runbooks/console.md) and is not shown in the portal.

### `GET /usage`

The tenant's storage against its quota, and its library in counts.

```json
{"tenant_id": "t-example", "used_bytes": 7340032, "quota_bytes": 536870912,
 "basis": "usage_report", "basis_note": "As of the last nightly usage report; uploads since then are not counted yet.",
 "percent_used": 1.4, "remaining_bytes": 529530880, "near_quota": false, "over_quota": false,
 "library": {"assets": 212, "by_state": {"ready": 198, "rendering": 9, ...}, "by_media_type": {...}}}
```

| Field | Meaning |
|---|---|
| `used_bytes`, `quota_bytes` | As the tenant record holds them (docs/data-model.md) |
| `basis` | Where `used_bytes` comes from (below) |
| `percent_used`, `remaining_bytes` | Derived from the two, when there is a quota |
| `near_quota` | At 90 % of the quota or more |
| `over_quota` | Above it |
| `library` | Counts of the assets the portal shows, by state and by media type. Counts, not sizes |

| Parameter | Meaning |
|---|---|
| `library` | `false` to leave the counts out (they read the whole library) |

**`basis`.** The portal shows the usage figure the tenant record holds and does not compute one: two
ways of adding up storage would disagree, and a customer would see both. `basis` says where the
figure comes from:

| Basis | Meaning |
|---|---|
| `usage_report` | Written by the nightly usage report (docs/runbooks/usage-report.md). Uploads since the report last ran are not in it |

When what keeps `used_bytes` changes, `basis` changes in the same release (`services/portal/usage.py`),
and this table says what the new basis means.

### `GET /kinds`

The rendition kinds in service, from their profiles, and the retired ones:

```json
{"kinds": [{"kind": "preview", "content_type": "image/webp", "applies_to": ["video", "image"],
            "filename": "preview.webp"}, ...],
 "retired": []}
```

A client that shows a column per kind builds it from this answer, not from a list of its own.

## Routes added by other components

Some things customers do in the portal are not the portal's: they write, or keep a store of their
own. Those features add their routes to PortalAPI from their own component, on their own function,
so that mv-portal stays a reader:

```python
# deploy/components/<feature>.py
ORDER = 75                     # before portal_api (76): the function must exist first
PORTAL_ROUTES = [{"method": "POST", "path": "/assets/{id}/<things>", "function": "mv-<feature>"}]
PORTAL_REVISION = 1            # raised whenever PORTAL_ROUTES changes
```

`portal_api` collects `PORTAL_ROUTES` from every component module when it deploys, adds them to the
API next to its own, and publishes the stage again when its own `REVISION` or any contributor's
`PORTAL_REVISION` changes (the stage records them together, `1+<component>.<revision>`). It refuses,
before touching the API, a contributed route that takes a method and path the portal answers or
another contributor took, a route onto `mv-portal`, a contributor without a `PORTAL_REVISION`, and one
that does not deploy before it.

A contributed route is part of the customer's portal and keeps its rules: the tenant from
`X-Tenant-Id`, `404 not_found` for an asset the portal does not show (state `deleted`, another
tenant's) exactly as here, the error shape and codes above, and files read from the record and the
profiles, never from a list of kinds. Its function's role grants what that function does.

## Changing the portal

- **Files are files.py's.** Anything that shows or counts an asset's files asks
  `services/portal/files.py`. When what makes up an asset's files changes, that module changes, and
  every answer follows. A route that reads a record attribute about files directly is a second
  answer that will disagree with the first.
- **Kinds come from profiles.** No kind is named in `services/portal/`; the portal's tests fail when
  one is (`tests/portal/test_no_kind_names.py`).
- **Listings read through a projection.** `library.projected()` names every attribute a listing
  reads. An attribute a summary or a file entry needs is added to the module that reads it
  (`presenter.LISTED`, `files.ATTRIBUTES`), and is projected from then on.
- **Visibility is one rule.** What the portal hides is `visibility.HIDDEN`; listings, counts,
  facets, lookups and single-asset routes all ask `visibility.shown`.
- **Usage is the record's.** The portal shows `used_bytes`; it does not add up storage. When what
  writes `used_bytes` changes, `usage.BASIS` and the table above change with it.
- **Read only.** The function's role reads the catalog and the tenant table. A feature that writes is
  another component's, added through `PORTAL_ROUTES`.
- **Publishing.** A change to `ROUTES` in `portal_api.py` goes with the function's routing
  (`services/portal/*_routes.py`), this page, and a higher `REVISION` (docs/runbooks/api-changes.md).
  `tests/portal/test_component.py` checks that the component, the function and this page list the same
  routes.
