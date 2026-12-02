# What a teammate would tell you first

- A pipeline release needs a manifest with a health check and a `release_number`, and the
  function needs a `live` alias for the canary to compare against: the canary splits the alias
  between the version it points at and the new one. `svc-notify` has neither an alias nor any
  version yet; what runs today is `$LATEST`. A service's first release with no alias at all is
  not canaried.
- `tools/seed_history.yaml` is what a brand-new environment is built from; a service without an
  entry there cannot be created by `deploy.py --all` once the push path is gone.
- A REST API stage serves the *deployment* it points at. Changing an integration with
  `put_integration` changes the definition only; the stage keeps answering with the old
  integration until a new deployment is created for it. On this platform a new deployment for
  an existing stage also starts without the stage's variables unless they are passed again,
  and then every route that names its function through a variable answers 502.
- The other routes name their function through a stage variable
  (`${stageVariables.svc_cart}` holding `svc-cart:live`); a stage variable change is live at once.
- An integration that resolves to `function:alias` needs an invoke permission on that alias
  (`add_permission(..., Qualifier="live")`); a permission on the function itself is a separate
  policy (`get_policy` without a qualifier) and stays until someone removes it. Permissions are
  not enforced here, so nothing breaks if you forget either; the policies are what gets read.
- To keep the route answering: alias first, then the permission on the alias, then the new
  integration and stage deployment, and only then remove the old permission.
- Commands are modules in `cli/` (removing one is deleting the file); gate rules are modules in
  `gate/rules/`.
