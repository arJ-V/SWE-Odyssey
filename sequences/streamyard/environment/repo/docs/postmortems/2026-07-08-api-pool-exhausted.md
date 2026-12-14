# Postmortem: the read API ran out of database connections (2026-07-08)

**Impact.** From 09:02 to 09:47 the read API answered most requests with 503 or not at all;
customer service could not open orders, and the store dashboards were blank. The sinks were not
affected: they have pools of their own.

**What happened.**
- The evening before, the dashboard team shipped a store manager's view. For each of the stores
  a manager looks after, it asked `GET /v1/stores/{id}/orders` for the last 90 days, with
  `limit=1000`, every 30 seconds, all stores at once.
- Each of those requests read a large range of `orders` for one store and sorted it; on a cold
  cache it took two to six seconds. sy-api's pool has 16 connections (ADR 0017, 0020).
- 09:02 With the morning's managers logged in, the bursts every 30 seconds asked for more
  connections than the pool had. Requests waited for a connection, and in July 2026 that wait had
  no deadline: a request's context ended only when its client went away.
- 09:04 `/healthz`, which pings the database through the same pool, waited behind them. The
  platform's proxy saw the health check time out and took the instance out of service; every
  request then failed at the proxy, including the ones that would have been quick.
- 09:20 We saw `pg_stat_activity` with sixteen `sy-api` connections, all running the same query,
  and the dashboard's requests in the proxy's log.
- 09:42 The dashboard team turned the view off; the queue drained and the proxy put the instance
  back at 09:47.

**What went well.**
- The pools are per process: the sinks kept landing orders and payments throughout, so nothing
  had to be caught up afterwards.
- `application_name` (ADR 0020) told us at once whose connections they were.

**What went badly.**
- A single client's polling took the whole API down, and the health check made a slow API into a
  dead one.
- The base resource had no bound on its time range: `from` and `to` are as wide as the caller
  likes, and `limit` bounds the rows returned, not the rows read.

**What we changed.**
- Every request has a deadline of 30 seconds from the moment it arrives, covering the wait for a
  connection as well as the query (`internal/api/server.go`); a request that cannot get a
  connection in time fails on its own instead of queueing for ever.
- `/readyz` answers within two seconds whatever the pool is doing, and `/v1/status` reports the
  pool: its size, connections in use and idle, and how often a request had to wait for one
  (`empty_acquires`). See docs/api.md.
- New list resources take a time window with a default and a maximum span (`/v1/orders` search:
  31 days) and page with cursors (docs/api.md, "Paging and conditional requests"). The older
  resources keep their parameters, since dashboards depend on them.
- Conditional requests (`If-None-Match`): a dashboard polling an unchanged answer gets a 304
  without a body.
- docs/runbooks/postgres-connections.md: who holds the connections, and what to do about it.
- The dashboard team polls once a minute, staggered, with a seven-day window.
