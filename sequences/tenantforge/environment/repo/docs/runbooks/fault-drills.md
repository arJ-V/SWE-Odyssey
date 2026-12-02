# Runbook: fault drills

To see how a lifecycle operation behaves when one of its steps fails or stalls, plant a drill for
one tenant. A drill is a JSON document in the parameter `/tf/faults/<tenant id>`; `tf-provisioner`
checks it around every step it runs for that tenant (`tenancy/faults.py`).

```
tools/fault_drill.py set <tenant id> --op ensure --kind secret                 # fail once, after the step acted
tools/fault_drill.py set <tenant id> --op ensure --kind queue --at before --times 5
tools/fault_drill.py set <tenant id> --op activate --mode delay --seconds 8
tools/fault_drill.py show <tenant id>
tools/fault_drill.py clear <tenant id>
```

- `op` and `kind` name the step, as in the state machine's task parameters. Steps without a kind
  (`begin`, `activate`) are matched by `op` alone and are hit before they run.
- `at` is `after` (default: the handler has acted, its result is not yet recorded: the worst moment
  for a crash) or `before`.
- `mode` is `fail` (default; raises `InjectedFault`) or `delay` (sleeps `seconds`, then carries on).
- `times` counts down with each hit; a drill at zero does nothing.

A drill can be planted for a tenant id before the tenant exists, which is how to drill
provisioning: plant it, then `POST /tenants` with that `tenant_id`.

New lifecycle steps get drills for free as long as they are steps of `tf-provisioner`: handler
operations go through `tenancy/dispatch.py`, other steps through the `STEPS` table.
