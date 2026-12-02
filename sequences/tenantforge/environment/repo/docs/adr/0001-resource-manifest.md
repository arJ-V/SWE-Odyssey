# ADR 0001: the resource manifest

Status: accepted

## Context

A tenant owns several AWS resources. Early on, provisioning was one long function, and every new
feature that touched "all of a tenant's things" (status pages, cost reports, clean-up) carried its
own list of what those things were. The lists drifted, and resources were forgotten.

## Decision

`tenancy/resources.yaml` is the one list. Each entry is a *kind*. A kind has a handler module
`tenancy/handlers/<kind>.py` with three functions:

- `ensure(tenant)` brings the kind into existence and returns the entry to record;
- `status(tenant)` says whether the record matches the account;
- `remove(tenant)` takes the kind away.

Rules that follow from it, all checked by `tfctl verify`:

- every kind has a handler, and every handler belongs to a kind;
- code outside `tenancy/handlers/` does not create per-tenant resources;
- a lifecycle state machine lives in `machines/`, is registered under `machines:` in the manifest,
  and declares what it `covers`: which handler operation it runs for every kind and in which
  direction. The gate reads the definition and checks that its task states really do that. A task
  state that runs a handler passes `{"op": ..., "kind": ..., "tenant_id": ...}` to `tf-provisioner`.

Order matters: a kind may use what the kinds above it recorded (the mapping needs the queue's ARN,
the role policy needs the queue, the parameters and the secret).

## Consequences

Adding something a tenant owns means adding a kind, its handler, and a state in every machine that
covers the manifest; the gate fails until all of them agree. `remove` is required by the interface
but only placeholders exist so far, because nothing removes tenants yet.
