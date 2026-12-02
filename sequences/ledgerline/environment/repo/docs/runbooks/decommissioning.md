# Taking something out of service

Deleting a component's module stops it being deployed; it does not remove what is already in an
account. Every environment has to lose the resources, so removal is part of the deploy:

1. Remove the component module, the service code and the role's policy document.
2. List the function, its role and any rule in `deploy/retired.yaml`. The `decommission`
   component removes listed resources on every deploy (a function goes with its event source
   mappings and permissions, a role with its policies) and does nothing when they are already
   gone.
3. If the function was behind `LedgerAPI`, change its route in
   `deploy/components/payments_api.py` and release the API (`api-release.md`). A retired
   endpoint answers `410` from a mock integration rather than disappearing, so that callers get
   a clear answer: `{"method": ..., "path": ..., "mock": {"status": 410, "body": {...}}}`.
4. Remove whatever referred to it: tools, documentation, exemptions in `gate/config.yaml`.
5. `python3 deploy/deploy.py --all`, then check that the resources are gone.

Entries stay in `deploy/retired.yaml`: an environment that was offline for a year must still
lose the resource when it comes back.
