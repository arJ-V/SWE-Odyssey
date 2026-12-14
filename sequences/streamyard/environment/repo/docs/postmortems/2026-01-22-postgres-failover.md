# Postmortem: Postgres failover during the morning peak (2026-01-22)

**Impact.** Sinks failed writes for 3 minutes; the read API returned 503 for 2 minutes.

**What happened.** The primary was replaced after a disk alert. Pools held dead connections until
their idle timeout; handlers retried against them.

**What we changed.**
- `pkg/pg` pools drop idle connections after a minute and ping at open.
- The API's `/healthz` checks the database, so the proxy takes the instance out while it cannot
  answer.
