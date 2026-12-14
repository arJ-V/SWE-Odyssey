# ADR 0016: Client caching beyond normalization: when data is fetched, kept and forgotten

Status: accepted

## Context

ADR 0004 settled what the client cache *is*: one copy of each entity under `type:id`, queries built
from key families, and writes that name the families whose lists they change. It said nothing about
*time*: when a query is fetched again, how long data is kept, what happens when twenty components
ask for the same thing, or which state is not the cache's at all. Each view answered those questions
for itself, and the answers drifted:

- a board of a few hundred cards asked for each card's comments separately, and a poll multiplied it
  ([the cache stampede](../postmortems/2026-10-cache-stampede.md));
- the activity page took old copies of tasks into the cache as if they were current, and every view of
  those tasks showed the old title until a reload (fixed in `views/activity/events.ts`);
- filters were kept in the cache under made-up keys in one view, in the address in another, and in
  module variables in a third.

This record writes down the answers the store (`packages/client/src/cache/store.ts`) and the views
now follow.

## Decision

### Fetching

- **A query is fetched when a view first watches it**, and then not again because time passed. There
  is no expiry, no `staleTime` and no refetch on window focus.
- **A query is fetched again when a write invalidates its family** (`useMutation`'s `invalidates`, a
  manifest command's `invalidates`). An active query (one a mounted view watches) is refetched at once;
  an inactive one is marked stale and fetched when a view next watches it (`invalidate` and `watch` in
  `store.ts`). Only the current workspace's queries are touched: a write changes one workspace's data.
- **One request per query at a time.** Every component that watches the same key shares the request in
  flight (`inflight` in `store.ts`); twenty cards watching one key make one request.
- **Per-item extras are one query per list, never one per item.** What a list shows beside each item's
  own fields comes from a query for the whole list: comment counts per task come from
  `keys.commentCounts(ws, projectId)` (`packages/client/src/views/tasks/meta.ts`), assignee names from
  `keys.membersList(ws)`. A view that would need a query per row needs a route that answers for the list
  first.

### Polling

The app keeps no connection open, so a view that must show other people's changes asks again on a
timer. A poll:

- runs only while the page is visible (`document.visibilityState === "visible"`), and stops when its
  view unmounts;
- refreshes by invalidating **one family in the current workspace** (`store.invalidate([family], ws)`),
  never by calling `fetch` itself, so it shares the store's request-per-query rule and refreshes every
  view of that data at once;
- is declared beside its view with its period as a named constant: the Inbox count
  (`COUNT_EVERY_MS`, one minute, `views/inbox/inboxApi.ts`) and an open discussion (`REFRESH_MS`, 30
  seconds, `views/comments/Discussion.tsx`).

Invalidating a family refetches **every** active query of that family in the workspace. Choose a
polled query's family with that in mind: the Inbox count shares `notifications.list` with the Inbox's
lists, so an open Inbox page is refreshed by the count's poll as well, which is intended; a family with
many active members (a project's tasks on a board) must not be polled. ADR 0014 counts polls as load:
a new one needs a reason in its review.

### Keeping and forgetting

- **The cache lives in memory, per browser tab.** Nothing the API answered is written to
  `localStorage`, `sessionStorage` or IndexedDB. A reload starts empty.
- **Signing out forgets everything** (`store.clear()`, called by the top bar's sign-out), so the next
  person on the machine sees nothing of the last one's.
- Entities and queries are not evicted while the tab lives. A session reads a few thousand entities
  at most; if that changes, eviction of unwatched queries comes before anything else.

### What is not the cache's

- **Where you are is the address.** Which project, which task is open (`?task=<id>`), the search
  (`/w/<slug>/search?q=...`), the activity filters (`?kind=&period=&id=`): a link reproduces the view.
- **How a person likes a view** is per tab, in `sessionStorage`, and never sent: the board's filters
  per project (`views/board/filters.ts`). It is not data, so it is never in a query key.
- **What a person is doing right now** (a selection on the board, `views/board/selection.ts`; a draft
  comment) is component or module state and dies with the page.
- **History is not current data.** An answer that holds old copies of an entity (the activity log's
  `before` and `after`) is taken in as plain values: `asHistory` in `views/activity/events.ts` renames
  their `type` to `entityType`, so the store does not file them as entities and replace the live copies.
  A new answer that carries snapshots either leaves `type` out of them (as notifications do: `entity`
  and `entityId`, never `type` and `id`) or is read through a function like `asHistory`.

### Writes

A write's result reaches the views through its answer (taken into the store, ADR 0004) and the
refetch of the families it invalidates (`packages/client/src/cache/useMutation.ts`). Views do not
change cached data by hand, and there are no optimistic updates: a view shows a change when the server
has accepted it. A slow write shows its pending state (`pending` from `useMutation`), not a guess.

## Consequences

- Data a person is looking at is as fresh as the last write anyone made through this tab, or the last
  poll of its family; a change someone else makes appears on reload, on a write that invalidates the
  same family, or on the next poll where there is one. That is the trade we make for an app that keeps
  no connection open.
- Rules a reviewer checks (no gate rule): polls invalidate and stop when hidden; no per-row queries;
  snapshots do not carry entity identity; nothing from the API in browser storage.
- Unit tests pin the store's rules (`packages/client/src/cache/store.test.ts`: normalization, one request
  per query, invalidation by workspace); `docs/runbooks/testing.md` says how to run them.
