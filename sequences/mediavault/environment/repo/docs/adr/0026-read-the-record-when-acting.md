# ADR 0026: consumers read the record when they act, and keep no copy of it

Status: accepted

## Context

Around the pipeline there are now several features that act on an asset long after the catalog
last changed it: a share link used days after it was made, a webhook delivered hours after its
event, an export that copies page after page, a cached delivery answer, a search result. Each of
them could keep what it needs from the record at the time it was made. Each copy is a second answer
to "what does this asset look like now", and the two answers part ways the first time the record
changes: a share keeps serving a file the owner has replaced, a webhook announces a URL that no
longer exists, an export lists an asset that was deleted between its pages.

## Decision

A feature reads the asset's record, the tenant's record and the registry of kinds (ADR 0001) at the
moment it acts, and keeps pointers, not copies.

- **Shares** keep the tenant, the asset and the kinds named; whether the asset is shown and what files
  it has are read when the link is used (`services/shares/partner_routes.py`, `common/shares.py`).
- **Webhook deliveries** are queued as pointers (tenant, event, endpoint; `services/webhooks/queueing.py`):
  the endpoint's address and secret are read when the message is handled. An event's body is the one
  thing kept, because it states what happened at that moment; it is the API's view of the record
  (`common/views.py`), never more.
- **Exports** plan by asset ids and read each record again when its page is copied
  (`services/export/tasks.py`): an asset deleted since the plan is left out.
- **The edge** keeps delivery's answers, never records, for a short time bounded by the links in them,
  and is purged by every change of the record (ADR 0017, `services/edge/purge.py`).
- **Search** keeps derived documents, rebuilt from the record on every change and from the catalog when
  in doubt (ADR 0016); it never answers what the record says without the record's change behind it.
- **Analysis** keeps its results with a fingerprint of the original they describe, and reads the record
  on every request to decide whether to show them (`services/analyze/routes.py`).
- **The console** shows the tenant's settings from the record on every request
  (`services/admin/watermark_routes.py`, `show`); nothing caches where a tenant's settings point.

What "shown" means is the same everywhere: an asset in one of the states in `HIDDEN`
(`services/portal/visibility.py`, and the same tuple in every contributor, ADR 0021) is answered as if
it did not exist. Which files an asset has is decided from the registry and the record's catalog
fields, never from a list of kinds written into a feature.

## Consequences

A change to the record shows everywhere at once: a deleted asset is gone from the portal, its shares,
search and new exports without any of them being told, and back when it is restored. A new kind shows
in all of them without a change to any.

Every action costs a record read. They are key reads (a `GetItem`, or a `BatchGetItem` per page),
small next to the work around them.

A feature that wants to keep a copy for speed writes down here what it keeps, how it learns that the
record changed, and how long a stale copy can live. The edge is the example (ADR 0017).

## Enforcement

Review, and the agreement tests: `tests/export/test_agreement.py` (export, shares and the portal list
the same files and hide the same states), `tests/analyze/test_component.py` (analysis hides what the
portal hides), and each feature's tests that delete and restore an asset.
