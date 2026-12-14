# Postmortem: schema registry unavailable for 38 minutes (2025-10-14)

**Impact.** Every consumer stopped landing records for 38 minutes; lag peaked at 41k on orders.v2.
Nothing was lost.

**What happened.** The registry's backing topic hit a partition leadership change during broker
maintenance. Readers that met a writer schema id they had not cached failed to fetch it and
retried. Consumers restarted during the outage had empty caches and could not decode anything.

**What went well.** The runner treated registry errors as transient and retried; no record was
dead-lettered or skipped.

**What we changed.**
- `codec.Writers` caches parsed writer schemas per process; a registry failure is never cached and
  is not a property of the record (`codec.IsDecodeError` is false for it).
- Broker maintenance is announced in #streaming-oncall and avoids peak hours.
