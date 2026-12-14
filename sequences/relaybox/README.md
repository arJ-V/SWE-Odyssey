# relaybox

**Multi-tenant webhook relay.** The repository is about 1.4 M characters: a gRPC API, a fair dispatcher, workers, sealed (encrypted) secrets, SDKs, a portal and `relayctl`. Config changes go through an outbox, rows in the same transaction that feed the audit trail. Production is a Postgres snapshot plus NATS streams, with attempts, console history, revoked keys, leases and an ops ledger. Fixes ship as ledger ops steps; what carries over is where these records live.

The environment runs in Docker; its services run under Docker Compose. The team's command-line tool is `relayctl`.

| Ticket | Title | What it asks |
|---|---|---|
| RB-01 | Slow receivers are hammered after six retries | Every retry follows the documented schedule and `Retry-After`; report true next-attempt times. |
| RB-02 | Custom headers per subscription | Per-subscription custom headers: validated, signed, sent on every delivery, values never readable. |
| RB-03 | One tenant's import starves everyone | Stop one tenant's backlog starving others; each gets its plan's or contract's share. |
| RB-04 | Retire the HTTP ingest bridge | Move billing to an idempotent batch RPC, remove the bridge, release finance's held events. |
| RB-05 | Duplicates after scaling the dispatcher to four | Four dispatchers without duplicate sends or audit entries; retries survive a stopped dispatcher. |
| RB-06 | Event-type filters per subscription | Subscriptions choose event types; unwanted deliveries become `SKIPPED`, also on narrowing; honour waiting requests. |
| RB-07 | Signing-secret rotation | Add `RotateSecret`: sign with new and previous secrets for 24 hours; safe to retry. |
| RB-08 | The breaker never closes again | Get t-ember's ledger endpoint delivering at deploy; recovered endpoints resume on their own, fairly. |

Tickets run in this order. Each starts from the environment with the reference changes of the
earlier tickets applied and deployed. `tickets/<ID>/ticket.md` is all the agent is given; the
grader in `tickets/<ID>/tests/` runs against the live environment and is never shown to it.
