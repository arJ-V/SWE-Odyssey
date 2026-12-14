# ADR 0014: Limits on what a request may cost, not on how many requests

Status: accepted

## Context

Until API tokens (ADR 0009), every request came from the app, and the app's own habits set the load:
a page reads what it shows, a write refetches the lists it changes (ADR 0004), and two views poll.
Integrations changed that. A script runs as fast as its loop, from as many machines as its owner
starts, and retries the way its author thought best. The help-desk relay of
[the retry storm](../postmortems/2026-06-webhook-retry-storm.md) sent one command a few hundred times a
minute for most of an hour, and every one of those requests was valid: the right token, the right
scope, the right arguments.

After that incident the question was put directly: should the API count requests per client and
answer `429` past a threshold, as most public APIs do? This record is the answer, and the limits we
keep instead.

What we have to work with:

- **One API process** per environment (`bin/dockctl serve`, `packages/api/src/main.ts`), behind the
  platform's proxy. A counter in its memory is lost on every deploy and restart, and would be wrong
  the day a second process runs.
- **Postgres is the shared resource.** Every request that reads or writes takes a connection from
  one pool (`packages/api/src/db/pool.ts`, `WD_DB_POOL`, ten by default). When requests hold
  connections longer than they arrive, the rest wait in the pool's queue. That queue, not the
  request count, is what an outage looks like (see also
  [the migration lock postmortem](../postmortems/2026-07-migration-lock-timeout.md)).
- **The access log** (`access_log`, ADR 0009) already records every request made with a token,
  with its route, status and `User-Agent`, after the answer.

## Decision

### No request counting in the API

The API does not count requests, and there is no `rate_limited` code in
`packages/shared/src/errors.ts`. A limit on request rate belongs where every process's requests pass,
which is the platform's proxy, not in one Node process. We will not add an in-process counter.

### Every request's cost is bounded by its inputs

What one request may make the database do is limited by its schema, so a fast client gets many cheap
answers rather than a few ruinous ones:

| What | Limit | Where |
|---|---|---|
| A page of the activity log, of the access log, of a token's requests | 1-200 entries (default 50) | `ActivityQuery` in `schemas/activity.ts`; `AccessLogQuery`, `TokenRequestQuery` in `schemas/token.ts` |
| A page of the Inbox | 1-100 (default 30) | `NotificationListQuery` in `schemas/notification.ts` |
| Notifications marked read by id | at most 200 ids per request | `NotificationReadBody` |
| A page of search results | 1-50 hits, `offset` at most 500, a query of at most 200 characters | `SearchQuery` in `schemas/search.ts` (`SEARCH_QUERY_MAX`) |
| Comments that mention you | 1-100 | `extensions/comments/routes.ts` (`limitParam`) |
| A comment | 4000 characters, 20 mentions | `COMMENT_MAX_LENGTH` in `schemas/comment.ts`, `MAX_MENTIONS` in `commentText.ts` |
| A template | 100 tasks, 10 labels per task | `schemas/template.ts`, `MAX_TEMPLATE_TASKS` in `templateText.ts` |
| A macro | 20 steps | `extensions/macros/server.ts` |
| A token | 32 scopes | `TokenCreateBody` in `schemas/token.ts` |

Rules for new routes and commands:

- **A list that grows with use is paged.** Its query schema declares `limit` with a `maximum` and a
  cursor (`before`, an id, newest first) or an `offset` with a `maximum`. The repository applies the
  default when `limit` is absent; nothing answers "all of it".
- **An array argument has a `maxItems`**, and a text argument a `maxLength`. A command that loops over
  its argument (a template's tasks, a macro's steps) is bounded by that argument's limit.
- **Lists of a workspace's structure are answered whole**: its projects, one project's tasks, its
  members, its labels. They grow with the workspace, not with time, and the app shows them whole. If a
  workspace outgrows that, these are the routes to page first, which is a breaking change for their
  callers (ADR 0010, "Compatibility").

Reviewers check these rules; `bin/dockctl verify` does not. The contract (`docs/api/openapi.json`)
shows each limit as `maximum`, `maxItems` or `maxLength`, so a new unbounded list is visible in the
contract's diff.

### Work that grows with the workspace leaves the request

- Mail is composed and sent by the worker (`bin/dockctl worker`, ADR 0012), never in a request.
- Rebuilding search documents is the console's (`bin/dockctl search reindex`, ADR 0013); a request
  only writes the documents of what it changed.
- The followers of a change (`packages/api/src/changes/follow.ts`) run in the change's transaction, so
  they read through indexes and stay small (ADR 0012, "Consequences").

### The app polls little, and only while it is looked at

The app keeps no connection open. Two views ask again on a timer, and both only while the page is
visible (`document.visibilityState`): the Inbox count once a minute (`COUNT_EVERY_MS` in
`packages/client/src/views/inbox/inboxApi.ts`) and an open discussion every 30 seconds
(`REFRESH_MS` in `views/comments/Discussion.tsx`). A timer refreshes by invalidating one key family
in the current workspace (ADR 0016), never by fetching directly. A new poll needs a reason in its
review, and the same rules.

### Heavy callers are seen and stopped by people

- `bin/dockctl tokens requests <slug> --token <prefix>` and the Tokens page's "Requests of <name>" show
  what a token is doing; the `User-Agent` says which integration and version
  (`docs/api/guide.md`, "Good practice").
- A token that misbehaves is revoked: by its owner or the workspace's owners and admins on the Tokens
  page, or by ops for them with `bin/dockctl tokens revoke ... --by <who asked> --ticket ...`
  (`docs/runbooks/ops-console.md`). A revoked token answers `401` at once, and a well-behaved
  integration stops on `401` (guide, section 11).
- `docs/runbooks/on-call.md` says when on-call may ask for a token to be revoked without waiting for
  the workspace.

### If we ever count

Should the proxy's limit prove too coarse, an API-side limit would be: per token, never per address
(integrations share addresses, people share offices); on token requests only, never the app's
session requests; answered `429` with `{"error": "rate_limited"}` and a `retry-after` header in
seconds; a new code in `errors.ts` and in the contract. Announcing it is a compatibility matter
(ADR 0010): integrations are told in the guide before it ships, as they already are to back off on
`5xx`.

## Consequences

- No integration is refused for being fast. One that is slow on our side is refused by the pool's
  queue instead (timeouts at the proxy), and is found in the access log.
- Every new list route and every new array argument carries a limit in its schema; the contract shows
  it.
- On-call's tool for a runaway integration is revocation, not a threshold: the people who own the
  integration are told, and the access log shows them what it did.
- The proxy's own limits are the platform team's; they are not described in this repository.
