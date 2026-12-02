# What a teammate would tell you first

- What a tenant owns is the list of kinds in the resource manifest; each kind's handler has
  `ensure`, `status`, `remove`, and one Lambda runs one handler operation per invocation and writes
  or drops the kind's record entry. A state machine lives in `machines/`, is registered in the
  manifest and declares which operation it runs for every kind in which order; the gate checks the
  definition (ensure in manifest order, remove in reverse). The provisioning deploy component
  deploys every registered machine.
- All per-tenant names come from the naming module; the gate fails names built anywhere else, and
  fails code outside the handlers that derives a resource name from a tenant id instead of reading
  the record. Give the naming functions the cell, and keep everything else on the record.
- The tenant's state changes only through the state module, and a move changes no state: it changes
  which cell the tenant is placed in. Job intake sends to the queue recorded for the cell the tenant
  is placed in at that moment, and the worker refuses a job that did not arrive on the tenant's
  current queue (it comes back after the 20-second visibility timeout, behind newer jobs). So both
  mappings have to be paused before jobs are copied, the jobs copied before the tenant is switched,
  stragglers copied again after the switch, and only then the target mapping enabled.
- The worker stores a result once per job id, so a job copied twice is harmless.
- A mapping deleted while it is disabled never goes away on this emulator and blocks the queue
  from being mapped again; enable it before deleting it. A queue can have only one mapping to the
  function.
- Deleted queue names cool down for 60 seconds (the cooldown module), so rolling back and moving
  again at once fails at the queue step.
- Fault drills are a parameter per tenant that the provisioner checks around every step: handler
  operations by `op` and `kind`, other steps (those in the provisioner's step table) by `op`.
- The workstation identity cannot write the registry; a one-off rewrite of existing records is done
  by the provisioner, started from a migration module on deploy.
