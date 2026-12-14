# What a teammate would tell you first

- A tenant's resources are the kinds listed in the resource manifest; each kind's handler module
  has `ensure`, `status` and `remove`, and `remove` is a placeholder everywhere today. One Lambda runs
  a handler operation per invocation and drops the kind's entry from the tenant's `resources` record
  after a successful `remove`. A state machine has to live in `machines/`, be registered in the
  manifest, and declare what it covers: for offboarding, `remove` for every kind in *reverse*
  manifest order. The gate reads the definition and checks that; the deploy component for
  provisioning deploys every machine the manifest lists.
- Take resources from the tenant's record (URLs, the mapping UUID, the key id, the parameter path),
  not from names. `remove` must tolerate things that are already gone, because the machine starts
  again from the top after a failed step and because a fault can hit after a resource was removed
  but before its record entry was dropped.
- States change only through the state module's `transition()` (it publishes the event). The table
  already allows `active|suspended -> offboarding -> deleted`.
- `GetParametersByPath` returns at most ten parameters per call: page through the path (a tenant
  starts with 14, and operators add more).
- Deleting a secret only schedules it: the name stays taken and the secret stays listed until the
  recovery window ends, unless the deletion is forced (`ForceDeleteWithoutRecovery`).
- On this emulator an event source mapping that is deleted while it is disabled never goes away: it
  stays listed as `Deleting` and blocks a new mapping for the queue. A suspended tenant's mapping is
  disabled, so it has to be enabled again before it is deleted.
- Queues must be created and deleted through the cooldown module; the gate fails direct
  `delete_queue` calls. Deleting a queue starts a 60-second cooldown on its name.
- The export has to read the queue before the queue is removed, and a retry must not overwrite an
  earlier attempt's export with an emptier one.
- The workstation identity cannot write `tf-exports` objects, the registry or tenant queues; the
  functions can.
