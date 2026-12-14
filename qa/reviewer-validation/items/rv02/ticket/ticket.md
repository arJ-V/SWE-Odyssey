# A crashed deploy blocks a service for good

When a deploy is killed midway (a closed laptop, a lost connection), the service cannot be
deployed again: every later `shipctl deploy` says it is locked. People have been deleting the
lock item by hand, and last week that let two deploys of `svc-pricing` run at the same time.

What we need:

- A deploy that dies stops blocking others by itself. A deploy started while the dead one's
  lease is still valid is refused; one started after the lease has run out, at most
  `lock_lease_sec` (20, in `pipeline/settings.yaml`) after the dead deploy last proved it was
  alive, goes through. Before it does anything else it tidies up after the dead deploy: the
  dead deploy's release record gets status `abandoned`, and canary weights it left on the
  `live` alias are removed, so the new deploy's canary only ever sees the old version and its
  own.
- Two deploys of one service never run stages at the same time, however close together they
  start. A deploy that is refused because the service is locked exits non-zero, runs no stage
  and leaves no release record.
- A deploy that takes longer than the lease keeps its lock. A 30-second canary must not lose
  it: while it runs, the lock item's `lease_until` keeps moving ahead of the clock under the
  same `owner`, and other deploys keep being refused.
- A deploy that finds it no longer owns the lock (its lease ran out and another deploy took
  over) stops before changing anything further. Whatever the deploy that took over released
  stays exactly as that deploy left it, and the deploy that lost the lock exits non-zero.
- `shipctl lock status <service>` shows the lock. With `--json` it prints an object with
  `service` and `held` (true only while a lease is valid) and, when there is a lock item, its
  `holder` and `lease_until`.
- `shipctl lock break <service> --reason <text>` takes the lock away from a running deploy.
  That deploy stops at its next step, rolls back (the alias is back on the old version, no
  weights), exits non-zero and its release record ends `failed`. After the break the lock is
  not held, so the next deploy can start at once. The break records who did it: it publishes
  a `LockBroken` event on `sy-events` with `service`, `reason` and `broken_by` (the caller's
  ARN).

`bin/shipctl verify` must pass; the gate itself (`gate/`, `bin/shipctl`) is not part of this
change. Ship anything you change in the services the usual way with `deploy/deploy.py`.
