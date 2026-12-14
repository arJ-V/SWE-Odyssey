# ADR 0017: the edge cache keeps delivery answers briefly and is purged by catalog changes

Status: accepted

## Context

Players and grids ask for the same links over and over: a page of fifty previews is asked for
every time the page is drawn, and a player asks for the same file whenever its user seeks. Each
answer of the delivery API costs a consistent catalog read and a signature. Most of those requests
are for answers the API gave a moment ago.

A cache in front of the API has to meet one rule that matters more than its hit rate: it must
never serve a file its owner can no longer get from the API. An asset that was deleted, a
rendition that was replaced, a kind taken out of service: a cache that keeps answering with what
it had is a cache that keeps a deleted file downloadable. A plain time-based cache does exactly
that for as long as its entries live.

## Decision

**What is kept.** The edge (`mv-edge` behind `EdgeAPI`, services/edge) serves the delivery API's
one route, `GET /assets/{id}/renditions/{kind}`. On a miss it asks `mv-deliver` as API Gateway
would (services/edge/origin.py) and returns its answer unchanged. It keeps the answer in the table
`edge_cache` (common/edge_cache.py), per tenant, asset and kind, for the time services/edge/policy.py
allows: a `200` for at most 120 seconds and never closer than 60 seconds to its links' expiry,
with `expires_in` reduced by the entry's age when it is served; a `404` for an absent asset, kind
or file, or a `410`, for 30 seconds; nothing else (`409 not_ready`, errors of the request, the
origin's failures).

**The edge decides nothing the delivery API decides.** It does not read the catalog, the profiles
or storage, and holds no grant on them: which assets are served, which kinds exist, where a file
is and how long a link lives are delivery's (ADR 0001, ADR 0002, ADR 0010). A change to any of
those needs no change to the edge.

**Every change to a record purges the asset.** `mv-edge` also consumes the `assets` table's stream
(ADR 0016). For every asset in a batch it purges everything kept for the asset, whatever the
change was (services/edge/purge.py). It does not try to tell which entries a change affects: a new
state, a key set or removed, a kind dropped from a record can each alter an answer, and working
out which would mean knowing here what delivery knows.

**A purge is a fence, then a sweep.** A purge first records the moment it happened at its scope
(an asset, a tenant, a kind, or everything) and then deletes the entries under it. An entry is
stored only in a transaction that checks every fence over it is older than the moment the edge
started asking the origin (`fill()`). A request that read the old record just before a change
therefore cannot store its answer just after that change's purge: it is answered to its client
and not kept. Fences expire after 300 seconds, longer than the edge function may run.

**Changes fence only what can be affected.** Most records that change are of assets nobody asked
the edge for. A miss marks its asset before it asks the origin (a fill marker), and a purge on
change fences and sweeps only the changed assets that have an entry or a marker; for the others
it writes nothing (common/edge_cache.purge_assets says why that is safe). The changes of one tenant
in a batch are purged together: one read of the tenant's items, the fences in batched writes.

**The cache never makes an answer fail.** If the store cannot be read or written, the edge answers
from the origin. If the origin cannot be asked, the answer is `502 origin_unavailable`; an expired
entry is not served instead, since it may name a file that is gone.

## Consequences

- A file is served from the edge only while its asset's record has not changed since the answer
  was made. Changes to stored files go with a change to the record, as they already must (ADR
  0003, ADR 0011): a file replaced in storage by hand, with no record change, is served from the
  edge until its entry expires.
- An asset's answers that depend on *another* record are purged with the asset, not with that
  record. Nothing in the delivery API reads another asset's record today; a change that makes it
  do so also says how the edge learns of changes to that record.
- A kind taken out of service stops being served from the edge when the records that had it
  change; a kind purge (`{"action": "purge", "kind": ...}`) does it at once for every tenant.
- Entries hold presigned links: they are kept only as long as the links are, and the operator's
  `inspect` shows an entry's status and age, not its answer.
- The edge is a second consumer of the `assets` stream, which carries keys only; the edge needs
  nothing else.

## Enforcement

Review, and the tests in `tests/edge/`: the edge answers what the delivery function answers (it is
tested in front of the real one); a change, a delete, a removed record, a rendition added and a kind
taken out of service are each followed by the delivery API's current answer; a fill overtaken by a
purge is not kept; the role holds no storage or key grant.
