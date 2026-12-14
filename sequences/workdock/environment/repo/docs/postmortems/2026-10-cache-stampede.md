# The board's comment counts refetched themselves into an outage (2026-10-13)

Status: final
Duration: 08:30 to 10:20 UTC, 1 hour 50 minutes
Impact: every workspace was slow from about 08:45 and many requests timed out at the proxy between
09:00 and 09:20. The board and the task drawer were the worst: cards without comment counts, then
error states with "Try again". No data was changed wrongly.

## Summary

The first release of the board view showed a comment count on each card by asking for each card's
whole comment thread, one query per card. An open discussion refreshed itself every 30 seconds by
invalidating the `comments.list` key family, and invalidation refetches every active query of the
family: on a board of 300 cards, 300 thread requests every 30 seconds, from each person with a task
open, including in background tabs. On the Monday morning after the release, planning meetings put
dozens of boards on screens at once. Counts are now one query per project, polls run only while the
page is visible, and ADR 0016 writes down both rules.

## Timeline (UTC)

| Time | What | Source |
|---|---|---|
| Friday | Board view released | deploy notes |
| 08:30 | Monday planning: boards opened across many workspaces; each board load sends one thread request per card | access log |
| 08:45 | `GET /api/w/:ws/ext/comments/tasks/:taskId` passes 4,000 requests a minute; p95 of every route above 3 s | access log, API log |
| 09:00 | Pool saturated; requests time out at the proxy; the board's error states appear, and "Try again" adds more requests | API log; support tickets |
| 09:04 | On-call paged | paging tool |
| 09:09 | `pg_stat_activity`: all API connections active, none waiting on locks; the access log grouped by route shows the thread route at 81% of requests, nearly all from sessions | on-call |
| 09:15 | The board's author identifies the per-card query and the discussion poll | the author |
| 09:20 | Decision: fix forward; the requests come from code already running in people's browsers | incident channel |
| 09:52 | Fix deployed (one counts query per project, polls only while visible) | deploy notes |
| 09:55-10:20 | Load falls as planning meetings end and people reload onto the new build | access log |
| 10:20 | Latency back to normal | API log |

## What happened

**Per-row queries.** A card showed its comment count by watching `keys.commentThread(ws, taskId)` and
counting the answer. The store makes one request per key at a time, so twenty components watching
one key make one request (ADR 0016), but 300 cards watching 300 keys make 300 requests. The route
that answers a project's counts in one request
(`GET /api/w/:ws/ext/comments/projects/:projectId/counts`) existed; the board did not use it.

**A poll that refetched a whole family.** The discussion panel refreshed its thread every 30 seconds
with `store.invalidate(["comments.list"], ws)`. Invalidation refetches every *active* query of the
family in the workspace (`invalidate` in `packages/client/src/cache/store.ts`), and every card's thread
query was active and in that family. One open discussion beside a board therefore refetched every
card's thread twice a minute. The timer ran in background tabs too, so people who had left a board
open since Friday joined in when their laptops woke on Monday.

**Retrying made it worse.** As answers slowed, cards showed the error state, and "Try again" refetched
its family, which is, again, every card's thread.

The access log made the diagnosis quick. It records every request to an extension route however it
is authenticated (ADR 0009), so the session requests from the board were there by route, which no
other log groups.

## Why it was possible

- **Nothing said a list's extras must come from one query.** ADR 0004 says how entities are cached,
  not how many queries a view may make.
- **Polling was each view's own design**, with no rule about visibility or the family it invalidates.
- **The board was tested on the sandbox,** whose projects have six tasks each. Six cards make six
  requests; nobody counted them.
- **Nothing could stop it quickly.** The requests came from code already running in people's
  browsers; only a release, and people reloading onto it, could change that.

## What went well

- The access log answered "which route, from whom" in one query.
- No data was at risk at any point: only reads multiplied.

## Actions

| Action | Where | Owner | State |
|---|---|---|---|
| Comment counts from one query per project | `packages/client/src/views/tasks/meta.ts` (`keys.commentCounts`) | client team | done |
| Polls run only while the page is visible and invalidate one family in the current workspace | `views/comments/Discussion.tsx`, `views/inbox/inboxApi.ts` | client team | done |
| Write down the caching rules beyond ADR 0004: per-item extras, polling, what is not cached | ADR 0016 | client team | done |
| Polls count as load in ADR 0014's budget | ADR 0014, "The app polls little" | API team | done |
| Try new list views on a project with a few hundred tasks before release | `docs/runbooks/testing.md` | client team | open |

## Lessons

- A cache that shares requests per key does not help when every row has its own key.
- Invalidating a family is a broadcast. Before polling a family, list its active members on the
  busiest page that can be open at the same time.
- A sandbox with six tasks per project hides every problem that grows with size. Count the requests a
  view makes, not only whether it renders.
