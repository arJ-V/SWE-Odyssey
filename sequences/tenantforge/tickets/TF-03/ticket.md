# Offboarding

When a customer leaves we currently do nothing, because nothing can take a tenant apart. Their
queues, role, key, secret and settings stay in the account for good. Add offboarding.

## The route

`DELETE /tenants/{id}` on `ControlAPI` (an operator route, no API key).

- It answers `202` when it starts (or restarts) offboarding, `200` with `"state": "deleted"` when
  the tenant is already deleted, and `404` for a tenant id that does not exist.
- Offboarding suspends the tenant first if it is still active, moves it to `offboarding`, does the
  work below in a new state machine named `DeprovisionTenant`, and ends with the tenant in state
  `deleted`. Each change of state is published as `TenantStateChanged`, as always (for a suspended
  tenant: `suspended` -> `offboarding` -> `deleted`).

## What offboarding does

1. **Export.** Before anything is removed, the tenant's unprocessed jobs and its stored data are
   written to the bucket `tf-exports` (create it as part of this change):
   - `s3://tf-exports/<id>/jobs.jsonl`: one line per job still in the tenant's jobs queue, each line
     the job message as it was queued (JSON with `job_id`, `tenant_id`, `payload`, `submitted_at`);
   - `s3://tf-exports/<id>/data.jsonl`: one line per item the tenant has in `tenant_data`, as plain
     JSON (`pk`, `sk`, `job_id`, `output`, `signature`, `run_seq`, `runs`, `completed_at`, numbers as
     numbers).
2. **Remove everything the tenant owns**, every kind in the resource manifest: both queues, the
   mapping, every parameter under its path (including parameters operators added later), its secret,
   its role and its API key (also out of the usage plan). The tenant's items in `tenant_data` are
   deleted once exported. Afterwards nothing that belongs to the tenant may remain in the account;
   a secret that is merely scheduled for deletion still counts as remaining, and so does a mapping
   that is still listed, whatever state it is listed in.
3. **Finish.** The tenant's state is `deleted` and its `resources` record is empty (`{}`). The
   registry item itself stays, and `GET /tenants/{id}` keeps answering `200`.

## It has to survive failure

Offboarding can fail partway. The tenant must then not be `deleted`, and repeating the `DELETE`
must finish the job: same end state, and an export that still holds everything that was exported
by the earlier attempt. We will test this with a fault drill on a `remove` step
(`docs/runbooks/fault-drills.md`). Repeating the `DELETE` for a tenant that is already deleted
changes nothing and publishes nothing.

## The gate

Handlers' `remove` functions are placeholders today. From now on `bin/tfctl verify` must fail when
a kind's handler has no `remove`, or one that is still the placeholder that only raises
`NotImplementedError`; the finding must name the handler file and `remove`. Add this as a new rule
module of its own under `gate/rules/`; leave the existing rules and the engine as they are.

The two tenants on the shared queue are out of scope.

Ship it the way this repository ships code: `bin/tfctl verify` must pass, and everything (function
code, routes, the new machine, the bucket) must be deployed with `python3 deploy/deploy.py`; our
release check compares what each function runs with what the repository packages.
