# What a teammate would tell you first

- A tenant's resources are listed in a manifest, one *kind* each, and each kind has a handler with
  `ensure`, `status` and `remove`. The provisioning state machine runs `ensure` for every kind in
  manifest order through one Lambda; when any step fails it starts again from the first kind, up to
  three attempts. So every `ensure` runs again after a failure, including the ones that already
  succeeded.
- What `ensure` returns is stored on the tenant's registry item under `resources.<kind>`, and that
  record is what the rest of the system uses to find the resource. If a step dies after creating its
  resource but before the record is written, the next attempt has no record of it: `ensure` has to
  look for the resource by its recorded id first, then by the name the naming module gives it, and
  only then create it. It must always return the full entry.
- Creating an SQS queue that already exists is not an error when the attributes are identical (you
  get the same queue back); with different attributes it is an error.
- A queue can have only one event source mapping to a given function. Creating a second one fails
  with a conflict; list the mappings of the queue to find the one that is there.
- Creating an API key with a name that exists does not fail: it makes a second key.
- Step Functions: starting an execution with a name that is in use returns the running execution if
  the input is identical, and fails with `ExecutionAlreadyExists` otherwise (also once that
  execution has finished). An execution name derived from the tenant id gives one execution per
  tenant.
- The fault drill hook (a parameter per tenant, honoured by the provisioner) lets you make a chosen
  step fail after it acted and before its result is recorded.
