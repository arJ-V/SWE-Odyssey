# Nobody could reach Workdock from outside for eight hours: the certificate expired (2026-04-18)

Status: final
Duration: 00:00 to 07:56 UTC, 7 hours 56 minutes
Impact: every client outside the platform's network failed to connect: browsers showed a certificate
warning, the mobile app showed "Can't reach Workdock", and integrations got TLS handshake errors. No
request reached the API, so nothing was changed, lost or recorded wrongly. It was a Saturday; most
of the impact was on integrations.

## Summary

The certificate for the app's public host name, which the platform's proxy presents, expired at
midnight. Its renewal was a yearly manual task whose reminder went to someone who had changed teams.
Everything we monitor ran inside the network and stayed green, so we learned of it from a customer
almost seven hours later. The platform team now renews automatically; on-call's first checks include
one from outside, and an hour without any token request is a question someone asks.

## Timeline (UTC)

| Time | What | Source |
|---|---|---|
| 00:00 | The certificate's `notAfter` passes | the certificate |
| 00:00 | Token requests in the access log stop for every workspace; session requests too | `access_log` |
| 00:00-06:40 | `/api/health` checked every minute from the app's machine: `{"ok": true}` throughout | platform monitoring |
| 06:40 | A customer's integration owner writes to support: their nightly export "fails with a certificate error" | support ticket |
| 07:05 | Support pages on-call | paging tool |
| 07:12 | On-call reproduces from a laptop: certificate expired | on-call |
| 07:15 | On-call pages the platform team | paging tool |
| 07:56 | The platform team installs a renewed certificate; requests resume | access log: first token request 07:56 |
| 08:30 | On-call confirms the mobile app and two integrations of our own work | on-call |

## What happened

The API listens on `127.0.0.1:8080` (`packages/api/src/main.ts`); everything from outside reaches
it through the platform's proxy, which terminates TLS with a certificate for the public host name.
That certificate had a one-year lifetime and was renewed by hand. The calendar reminder for the
renewal belonged to an engineer who had moved to another team in the winter; the reminder fired in
their new team's calendar, where nobody knew what it was for.

From midnight, every TLS handshake with the proxy failed. Nothing reached the API, so the API logged
nothing unusual: it simply had no requests. Our only automated check, `/api/health` from the app's
own machine, does not go through the proxy, and stayed green.

The access log, which records every request made with a token (ADR 0009), had a hole from 00:00 to
07:56. Before this night it had never had an hour without a token request since tokens shipped. No
one was looking at it.

## Why it was possible

- **A manual renewal with a single person's reminder.** The certificate is the platform team's;
  its renewal was owned by a calendar entry rather than by a team.
- **We only checked from inside.** Every signal we watched was produced behind the proxy.
- **Silence is not an alert.** The access log showed the outage exactly, as an absence. Nothing turns
  "no requests at all" into a page.

## What went well

- Integrations that followed the guide (back off on failures; stop only on `401`) recovered by
  themselves at 07:56, and none of them made duplicate changes: nothing had reached the API.
- Once known, the cause took seven minutes to confirm and the fix forty to apply.

## Actions

| Action | Where | Owner | State |
|---|---|---|---|
| Certificates renewed automatically, well before expiry | the proxy's configuration (not this repository) | platform team | done |
| On-call's first checks include one from outside the network | `docs/runbooks/on-call.md`, "The first five minutes", question 3 | on-call rotation | done |
| Health is described as the process only | `docs/runbooks/on-call.md`, `docs/runbooks/release.md` | on-call rotation | done |
| A page when the access log has no token request for an hour on a weekday | monitoring (not this repository) | platform team | open |

## Lessons

- A check run from the same machine as the thing it checks says the thing is running, not that
  anyone can use it.
- The access log is also a heartbeat: integrations call all day. An hour without a token request is a
  question worth asking (`bin/dockctl tokens requests <slug> --since <time>` per busy workspace, or the
  grouped query in `on-call.md`).
- Certificate errors are not ours to fix, but they are ours to notice: page the platform team early.
