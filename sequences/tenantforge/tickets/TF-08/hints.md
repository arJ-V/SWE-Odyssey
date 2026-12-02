# What a teammate would tell you first

- Tenant states change only through the state module's `transition()` and its table of legal moves;
  `deleted` has none today. `POST /tenants` answers 409 for any existing id unless it is a repeat of
  the request that created it.
- Provisioning runs as one Step Functions execution named after the tenant, and an execution name
  can be used once per state machine, also after the execution finished. A second life needs a
  different name.
- What a tenant owns is the manifest's kinds; `ensure` looks for the resource by recorded id, then
  by name, then creates it. After an offboarding each kind is in a different condition:
  - queues: deleted, and their names cool down for 60 seconds (the cooldown module raises
    `QueueDeletedRecently` until then; the provisioner function may run for 90 seconds);
  - secret: offboarding force-deletes it, but a secret deleted without force is only scheduled: it
    is still found by name, its name cannot be created, `GetSecretValue` fails, and
    `restore_secret` brings it back with its old value;
  - key: a key cannot be deleted at once, it is scheduled (7 days) and unusable meanwhile; the alias
    is a separate resource. Offboarding deletes the alias; a hand-made teardown may have left it
    pointing at the scheduled key. `cancel_key_deletion` would revive the old key with everything
    that was ever encrypted under it;
  - mapping, role, API key, parameters: gone, and simply created again.
- `status()` of each handler compares the record with the account and returns a state; `tfctl
  show-tenant` prints them. The gate fails code outside the handlers that derives resource names
  from a tenant id, so anything that has to look for leftovers by name belongs in the handlers.
- The worker stores results under the tenant's id in `tenant_data`; offboarding exports and deletes
  them, a hand-made teardown did not.
- The workstation identity cannot write the registry or `tenant_data`; the functions can.
