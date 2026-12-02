# What a teammate would tell you first

- Tenant states live in one module: the only way to change a tenant's state is its `transition()`
  function, which is conditional on the tenant's `version` and publishes `TenantStateChanged` on the
  bus itself. `active <-> suspended` is already a legal move. An operation that finds the tenant
  already in the wanted state must not call it again (no second event). The gate fails anything
  else that writes the state or publishes events on its own.
- What a tenant owns is recorded on its registry item under `resources`: the mapping's UUID, the API
  key's id and usage plan id. Use those; the gate fails code that looks resources up by name outside
  the handlers, and code that creates per-tenant resources outside a handler module. New operations
  on a kind (pause, detach) belong in that kind's handler module.
- An event source mapping can be disabled and enabled again in place
  (`update_event_source_mapping(UUID=..., Enabled=False)`); it keeps its UUID and the queue keeps its
  messages, which are then delivered in the order they were sent. Deleting and recreating a mapping
  gives it a new UUID, and a queue can only have one mapping to the function.
- API Gateway accepts a key only while the key is in a usage plan attached to the stage. Taking the
  key out of its plan makes the gateway answer 403 by itself; putting it back makes the same key
  work again.
- The worker keeps a `runs` counter per result and adds to it on every delivery, so a redelivered
  job counts twice today. The queue's visibility timeout is 20 seconds: a message the worker does not
  acknowledge comes back after that.
- All three functions package the shared `tenancy/` code; deploy `worker`, `provisioning` and
  `control_api` after changing it. `control_api` also publishes the stage, which is what makes new
  routes live.
