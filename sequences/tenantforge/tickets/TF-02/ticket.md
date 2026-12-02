# Suspend and resume

Billing needs to be able to stop a tenant that has not paid without destroying anything, and to
start it again when the invoice is settled. Today the only tool is deleting the tenant's API key by
hand, which loses the key and leaves the worker happily running whatever is still queued.

Add two operator routes to `ControlAPI` (no API key, like `POST /tenants`):

- `POST /tenants/{id}/suspend`
- `POST /tenants/{id}/resume`

## What we need

- Both answer `200` with a JSON body that has the tenant's `state` after the call (`suspended`,
  `active`). A tenant id that does not exist answers `404`.
- **Suspended means stopped, not gone.** The tenant's registry state is `suspended`. A request with
  the tenant's API key is refused with `403`. Its jobs queue is no longer consumed: jobs that are
  in the queue, or arrive there, stay there, and nothing of the tenant's is deleted.
- **Resume picks up where it stopped.** The state is `active` again, the same API key works again,
  and the jobs that waited run, once each, in the order they arrived. The tenant has the same
  queue, the same mapping to the worker and the same key as before it was suspended, and its
  `resources` record still names exactly what exists.
- **A job in flight is not lost and not doubled.** If the worker was in the middle of a job when the
  tenant was suspended, the job either finishes or goes back to the queue; after resume its result
  is stored exactly once (`runs` is 1) and nothing ends up in the dead-letter queue. From now on a
  job's result is stored at most once per job id, however often its message is delivered.
- **Repeating is harmless.** Suspending a suspended tenant, or resuming an active one, answers `200`
  and changes nothing: same `version`, no event.
- **Every change is announced.** Each real change of state publishes one `TenantStateChanged` on
  `tf-bus` (`active` -> `suspended`, `suspended` -> `active`), with the tenant's new `version`.

The two tenants on the shared queue are out of scope; nothing is checked for them.

Ship it the way this repository ships code: `bin/tfctl verify` must pass without changes to the gate,
and everything must be deployed with `python3 deploy/deploy.py` (routes included; our release check
compares what each function runs with what the repository packages).
