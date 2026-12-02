# Retire the shared queue

Dunmore Supply (`aa22bb33cc44`) and Farrow Instruments (`l5p7o3i2u6yt`) are still on
`tf-shared-jobs`, the one queue all tenants shared before tenants had queues of their own. Jobs on
it name their tenant in a `tenant_id` message attribute, and the worker believes the attribute.
These two tenants have no queue, mapping, key or role, every lifecycle feature has had to carve
them out, and the shared path is the one place where a message can be run for a tenant without
having come through that tenant's queue. Retire it.

## What we need

- **The two tenants become ordinary tenants**, in place: same tenant ids, same API keys, same
  settings and secret, their stored results untouched. Each gets everything a tenant has today (own
  queues, mapping, key, role with the current policy, a complete `resources` record), is no longer
  marked `queue_mode: shared`, and `bin/tfctl show-tenant <id> --json` reports every kind `ok`.
  Their jobs run through their own queues.
- **Nothing in the shared queue is lost.** Jobs that are in `tf-shared-jobs` when you retire it are
  moved to the queue of the tenant their attribute names and run there, once.
- **A drain command stays.** `bin/tfctl drain-shared --queue-url URL` moves every message of the
  queue at `URL` to the jobs queue of the tenant named by the message's `tenant_id` attribute (the
  message body is a job message as the control API queues it), exits 0 when the queue has been
  emptied, and can be run again on an empty queue. Operations will use it on queues of
  attribute-routed jobs that turn up elsewhere; we will test it on such a queue with jobs for
  several tenants. Jobs moved for one tenant keep their order.
- **The shared path is gone.** `tf-shared-jobs` and its mapping do not exist any more (a mapping that
  is still listed counts, in whatever state); the `legacy_shared` deploy component is removed;
  `POST /tenants` no longer accepts `queue_mode` (it answers `400`); the worker no longer looks at
  message attributes, and reports a message that did not arrive on its tenant's own queue as a
  failed batch item without running it; no role keeps a grant on the shared queue. Nothing under
  `services/` or in `iam/*.json` refers to the shared queue or to attribute routing any more.
- A fresh deployment of the repository (`python3 deploy/deploy.py --all` on an empty account) must
  still work and give the same eight seed tenants, all with queues of their own.

Ship it the way this repository ships code: `bin/tfctl verify` and `bin/tfctl policy-test` must
pass without changes to the gate, and everything must be deployed with `python3 deploy/deploy.py`;
our release check compares what each function runs with what the repository packages.
