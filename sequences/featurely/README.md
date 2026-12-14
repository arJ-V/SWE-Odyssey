# featurely

**In-house ML feature store.** The codebase is about 1.1M characters of Python, with DuckDB offline, Redis online and a `featctl` release tool. `bin/featctl deploy --all` restores a copy of production, with landing files, run history in `meta.runs`, and live Redis keys. Carried between tickets: the lock-and-amendment workflow, the event-identity rule, the backfill path and the key layout.

The environment runs in Docker; its services run under Docker Compose. The team's command-line tool is `featctl`.

| Ticket | Title | What it asks |
|---|---|---|
| FT-01 | Customer 30-day spend | Add a 30-day net spend feature with 60 days of history, plus a Risk rule using it. |
| FT-02 | Point-in-time training sets | Training rows must hold exactly what the online store served at each label's moment. |
| FT-03 | Zone board overcounts | The dispatch board counts too many orders; fix it for all of today and for nightly runs. |
| FT-04 | Retire the CSV export | Remove the nightly export; the churn scorer reads the SDK, with byte-identical scores. |
| FT-05 | Streaming order count and refund rate | Add two 7-day streaming features, fresh within a minute; Risk's rule uses the rate. |
| FT-06 | Churn v4 lost precision | The scorer gets values that differ from the training sets; make serving match training. |
| FT-07 | Refund rate version 2 | Add an amount-based refund rate that leaves out courier-damage refunds, beside version 1. |
| FT-08 | A member shows a stranger's refund rate | Customer `c_000417:2` reads 0.94 with no refunds; find why and fix for everyone. |

Tickets run in this order. Each starts from the environment with the reference changes of the
earlier tickets applied and deployed. `tickets/<ID>/ticket.md` is all the agent is given; the
grader in `tickets/<ID>/tests/` runs against the live environment and is never shown to it.
