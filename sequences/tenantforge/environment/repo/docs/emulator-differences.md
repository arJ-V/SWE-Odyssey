# Where the emulated account differs from AWS

We develop and test against an emulated AWS account. It is close, but the differences below have
each cost us a day at some point. Add to this list when you find another.

- **IAM is not enforced.** Any identity can call anything. Tenant isolation is therefore checked
  by us: policies are tested offline and the worker evaluates the tenant's policy itself (ADR 0004).
- **No queue-name cooldown.** AWS refuses a queue name for 60 seconds after a queue with that name
  was deleted; the emulator does not. We keep the rule ourselves (ADR 0006).
- **A disabled event source mapping cannot be deleted cleanly.** If a mapping is deleted while it
  is disabled, the deletion never finishes: `get-event-source-mapping` says the mapping does not
  exist, but `list-event-source-mappings` keeps showing it in state `Deleting`, and the queue cannot
  be mapped to the function again (the new mapping is refused as a duplicate). Nothing short of
  resetting the account clears it. A mapping must be enabled at the moment it is deleted; then it
  disappears within a few seconds. (Found when a mapping was disabled by hand during an incident
  and deleted afterwards.)
- **Step Functions keeps finished executions' names** exactly like AWS does: a name can be used
  once per state machine.
