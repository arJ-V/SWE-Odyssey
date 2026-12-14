# Runbook: due deliveries pile up

Alerts: `RelayDueBacklogGrowing` (page), `RelayOneTenantDominates` (ticket).

A backlog is normal for minutes at a time: an import, a tenant's batch job, a receiver that came back
and has hours of retries due. It needs a person when it keeps growing, or when other tenants stop
getting their webhooks.

## Look

```sh
relayctl top                         # who the latest dispatches went to; in flight per process
relayctl dispatch status             # paused? claim mode? expedite lanes?
relayctl fairness-report --since SEQ # dispatch_log per tenant since a seq
relayctl quotas list                 # weights, notes, expedite lanes
relayctl deliveries list --state pending --tenant T
```

Ask, in order:

1. **Is dispatching running?** `dispatch status` says if it is paused, and why
   (docs/runbooks/dispatch-paused.md).
2. **Is every dispatcher claiming?** In `top`, each dispatcher should have deliveries in flight when
   there is due work. One with none for minutes is stuck or gone (docs/runbooks/dispatcher-down.md).
3. **Are the receivers slow?** Workers wait on receivers. A tenant whose receiver answers in 5 s ties
   up its in-flight slots; its backlog grows while everyone else's moves. That is the system working
   as designed (ADR 0002): the tenant's own backlog, not everyone's.
4. **Who gets the dispatches?** In `top`, compare each tenant's share with its weight and the others
   due. How dispatching is shared is ADR 0002; expedite lanes are ADR 0014.

## Act

- **One tenant's own backlog, receivers healthy:** nothing to do; it drains at its share. Tell
  support so they can tell the customer.
- **A tenant needs its backlog sooner** (a contract, an incident on their side): open an expedite
  lane for a few hours (`relayctl dispatch expedite T --for 4h`). It is bounded (ADR 0014); others
  keep at least half.
- **Other tenants are not being served:** that is a defect or a misconfiguration, not load. Page the
  owning team with `top`, `dispatch status` and `fairness-report` output. Do not pause dispatching
  to "let it settle": a pause stops everyone.

Changes to quotas and plans go through the console (ADR 0011) and are recorded; say why in the note
(`relayctl quotas set T --weight N --note "..."`).
