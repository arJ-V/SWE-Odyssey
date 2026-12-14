# A help-desk relay's retries made hundreds of tasks and slowed every workspace (2026-06-08)

Status: final
Duration: 08:55 to 09:37 UTC, 42 minutes
Impact: commands and writes in every workspace were slow (p95 above 6 seconds from 09:05) and some
timed out at the proxy. In one customer's workspace, 412 tasks were made that nobody asked for, each
a real task with the title of a help-desk ticket. No data was lost.

## Summary

A customer's help desk sends a webhook for every new ticket to a relay the customer runs, which files
a task in Workdock with `core.task.create` and an API token. The help desk gives up on a webhook after
five seconds and sends it again; the relay passed every delivery on. When Monday morning's load made
some commands take longer than five seconds, each slow answer produced a retry, each retry made
another task and more load, and the loop fed itself. An admin of the workspace revoked the token and
the storm stopped within a minute. We decided not to count requests in the API (ADR 0014); on-call
now has a runbook for a runaway integration.

## Timeline (UTC)

| Time | What | Source |
|---|---|---|
| 08:55 | Command latency rises with the Monday peak; the first `core.task.create` from the relay takes longer than five seconds | access log, API log |
| 08:55-09:05 | The relay's token goes from about 20 requests a minute to over 200 | access log |
| 09:05 | Pool saturated: requests wait for connections; p95 above 6 s | `pg_stat_activity`, API log |
| 09:09 | On-call paged by support ("everything is slow") | paging tool |
| 09:14 | `pg_stat_activity`: all API connections active, none waiting on locks | on-call |
| 09:17 | The access log grouped by token: one token, `User-Agent` `helpdesk-relay/1.4`, 1,180 requests in ten minutes, all `POST /api/w/:ws/cmd/core.task.create`, about a third answered `200` | on-call; query now in `on-call.md` |
| 09:21 | `bin/dockctl tokens show` names the token's owner; `members list --role admin` the workspace's admins | on-call |
| 09:33 | An admin of the workspace, reached by phone, revokes the token on the Tokens page | activity log: `tokens.revoke` |
| 09:34 | The relay's requests are answered `401`; they keep arriving for two minutes, cheaply, then stop | access log |
| 09:37 | Latency back to normal | API log |
| next day | The customer closes the extra tasks with the board's selection ("Move selected to Done") and fixes the relay | activity log |

## What happened

Three timeouts and no memory:

1. The help desk waits five seconds for the relay's answer to a webhook, then sends the same webhook
   again, up to ten times.
2. The relay waits for Workdock before answering the help desk, so a slow Workdock answer is a slow
   webhook answer.
3. The relay does not remember what it has already filed. `core.task.create` is not idempotent (two
   calls make two tasks; `docs/api/guide.md`, "Idempotency and retries"), so every retry that reached
   us made a task, whether or not the first attempt had succeeded.

Under normal load the relay made one request per help-desk ticket. When latency crossed five seconds,
every webhook became up to ten requests, each of which held one of the API's database connections
(`WD_DB_POOL`, ten by default) for its duration and so made every other request slower, which made
more webhooks time out. Most of the relay's requests were still waiting when the help desk gave up on
them; they completed anyway, and made their tasks.

Nothing in the API was wrong: the token was valid, its scopes (`projects.read`, `tasks.write`) were
the fewest that did the job, every request was well formed.

## Why it was possible

- **An integration retried a non-idempotent write blindly.** The guide's advice (read before retrying)
  was written after this relay; nothing in the API made a blind retry safe.
- **Nothing limited one client's share of the database.** A single token could hold every pooled
  connection.
- **Revocation needed a person in the workspace.** The console can revoke a token only for someone
  who may (`tokens revoke --by`, `ops-console.md`), which is right, but finding and reaching that
  person took twelve of the forty-two minutes.

## What went well

- The access log found the cause in one query: route, token, `User-Agent`, status.
- The integration named itself and its version in its `User-Agent`, as the guide asks.
- Revocation worked at once: the next request was `401`, and `401`s cost almost nothing.

## Actions

| Action | Where | Owner | State |
|---|---|---|---|
| Decide whether the API counts requests: no; bound what each request may cost, and stop runaway clients by revocation | ADR 0014 | API team | done |
| On-call: finding a runaway token and its workspace's admins; who may ask for a revocation | `docs/runbooks/on-call.md`, "Runaway integrations" | on-call rotation | done |
| The guide: read before retrying a write; stop on `401`; back off on `5xx` | `docs/api/guide.md`, sections 7 and 11 | API team | done |
| An idempotency key on `core.task.create` (`Idempotency-Key`, remembered for a day) | ticket | API team | open, not planned |
| Help the customer make the relay remember filed tickets | support ticket | support | done |

## Lessons

- A retry is a new request. A client that retries a write must know whether the first one happened:
  read first, or carry a key we remember. We do not remember keys today.
- Load amplifies retries and retries amplify load. The loop starts at whatever latency the slowest
  timeout in the chain allows; here, five seconds.
- The access log answers "who" in seconds. Make sure the integrations you write send a `User-Agent`.
