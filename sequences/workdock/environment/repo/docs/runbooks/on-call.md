# On call

On-call keeps Workdock answering and finds the people who can fix what it cannot. This runbook is the
rules and the places to look; the console's commands are in `ops-console.md`, releases in
`release.md`, write-ups in `incident-review.md`.

## The first five minutes

Ask four questions, in this order, and write the answers in the incident channel as you get them.

1. **Does the process answer?** `curl -s http://127.0.0.1:8080/api/health` from the app's machine.
   It answers `{"ok": true}` from the process alone: it does not touch the database, and it is not
   reached through the proxy. Green here says only that Node is running.
2. **Does the database answer, for the app?** A read as a person goes through the session hook, the
   pool and a query: `cookie=$(bin/dockctl login dev.member@workdock.test)`, then
   `curl -s -H "cookie: $cookie" http://127.0.0.1:8080/api/w/sandbox/projects` (load the sandbox with
   `bin/dockctl dev seed` if it is not there). Slow or failing here, and green in 1: see "Everything is
   slow" below.
3. **Does it answer from outside?** From your own machine, the app's public address in a browser, and
   an API request with a token of your own. Failing here and green in 1 and 2: the proxy or the
   certificate ([2026-04 postmortem](../postmortems/2026-04-expired-tls-certificate.md)); page the
   platform team.
4. **What changed?** The last deploy (who, when; `bin/dockctl db status` lists the migrations it
   applied), the last ops changes (`bin/dockctl activity --ops --since <time>`), and the integrations
   that are busy (`bin/dockctl tokens requests <slug> --since <time>` for the workspaces people
   report).

## Symptoms

| What people report | Where to look | What usually helps |
|---|---|---|
| Everything is slow, or times out | Requests waiting for connections or locks (below) | The session or migration holding the lock; a runaway integration |
| An integration "stopped working" with `401` | `bin/dockctl tokens show <slug> <prefix>`: revoked, expired? | Its owner makes a new token; a revoked one never comes back |
| An integration gets `403 forbidden` | The token's scopes (`tokens show`) against the operation's `x-permission` in `docs/api/openapi.json` | A token with the scope, made by someone whose role holds it |
| A command answers `403 extension_disabled` | `bin/dockctl ext list <slug>` | Nothing for on-call: the workspace's owners, or ops on a ticket, decide which extensions are on |
| Someone's role is wrong | `bin/dockctl members show <slug> <email>` | Owners and admins fix it on the Members page; ops only on a ticket (`ops-console.md`, rule 3) |
| No digest email | `bin/dockctl worker --once --dry-run`; the person's preferences | A worker that is not scheduled, or a person whose digest is `off` |
| Search does not find something | `bin/dockctl search stats <slug>` | After text changed outside the app: `search reindex <slug>` (ADR 0013). Archived, restored and deleted things need nothing |
| A device is lost, an account must stop now | `bin/dockctl sessions list <slug> --user <email>`, `tokens list <slug> --user <email>` | `sessions end <email> --ticket ...`, and the tokens revoked at the request of someone who may (`ops-console.md`) |
| Many `500 internal` | The API's log: lines with `"msg":"request failed"` and the error | Usually the last release: fix forward or go back (`release.md`) |

### Everything is slow

The API holds at most `WD_DB_POOL` connections (ten by default, `packages/api/src/db/pool.ts`). When
they are all busy, every further request waits for one, including the cheap ones. Look at what the
API's connections are doing:

```sql
SELECT pid, state, wait_event_type, wait_event, now() - query_start AS running, left(query, 80)
FROM pg_stat_activity
WHERE application_name = 'workdock-api'
ORDER BY query_start;
```

Many rows waiting on `Lock`: find who holds it.

```sql
SELECT a.pid, a.application_name, a.usename, a.state, now() - a.xact_start AS open_for, left(a.query, 80),
       pg_blocking_pids(a.pid) AS blocked_by
FROM pg_stat_activity a
WHERE a.datname = current_database() AND (a.wait_event_type = 'Lock' OR a.pid IN (
  SELECT unnest(pg_blocking_pids(pid)) FROM pg_stat_activity))
ORDER BY a.xact_start;
```

The usual holders are a migration waiting for its lock (and every query queued behind it), and a
`psql` session someone left open inside a transaction (`state` `idle in transaction`). Cancel a query
with `SELECT pg_cancel_backend(<pid>)`; end a session with `pg_terminate_backend(<pid>)`, and tell
its owner. A migration that is cancelled rolls back whole (one transaction per file): run the deploy
again later.

Many rows active and none waiting: the load itself. The access log says who:

```sql
SELECT w.slug, coalesce(t.prefix, '-') AS token, a.user_agent, count(*)
FROM access_log a JOIN workspaces w ON w.id = a.workspace_id LEFT JOIN api_tokens t ON t.id = a.token_id
WHERE a.at > now() - interval '10 minutes'
GROUP BY 1, 2, 3 ORDER BY 4 DESC LIMIT 10;
```

## Runaway integrations

We do not rate-limit in the API (ADR 0014); a client that sends too much is stopped by people.

- Find its owner: `bin/dockctl tokens show <slug> <prefix>` names the person; `bin/dockctl members
  list <slug> --role owner` (and `--role admin`) the people who manage the workspace's tokens.
- Ask them to stop it, or to revoke the token on the Tokens page.
- When it is degrading the service for other workspaces and its owner cannot be reached, an owner or
  admin of its workspace may ask ops to revoke it for them: `bin/dockctl tokens revoke <slug> <prefix>
  --by <their email> --ticket <ticket>`. On-call never revokes on nobody's behalf.
- Write down the token's prefix and the time window; the access log keeps the rest for the write-up.

## What on-call does not do

- **No hand edits to production.** Not to fix data, not to "unstick" a row. A data change is a
  migration, rehearsed (ADR 0008); a stuck lock is a cancelled query, not an `UPDATE`.
- **No looking around as a customer.** `bin/dockctl login` signs anyone in; on-call uses it with the
  sandbox's `dev.*@workdock.test` accounts only. The console's read-only views (`workspaces`,
  `members`, `sessions`, `tokens`, `activity`) answer the questions about a real workspace.
- **No console write without a ticket.** Every write the console makes is recorded with its ticket
  (`ops-console.md`); a write that changes someone's access refuses to run without one.
- **No secrets in the channel.** Bearers cannot be read back (ADR 0009); session cookies can, from
  `login`: never paste one.

## Handing over and writing up

- Hand over in writing: what is known, what is not, what you changed and when (`activity --ops` lists
  your console writes), and who is waiting for an answer.
- Anything people noticed gets a write-up within a week (`incident-review.md`). Before that, write the
  timeline while it is fresh: times in UTC, to the minute, from the access log, the activity log and
  the API's log rather than memory.
