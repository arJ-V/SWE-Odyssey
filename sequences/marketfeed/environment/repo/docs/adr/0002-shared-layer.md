# ADR 0002: shared code ships as one Lambda layer

**Status:** accepted

**Decision.** Code used by more than one function lives in `common/` and is published as the
Lambda layer `mf-common`. Function packages contain their own `services/<name>/` directory and
`runtime/`, nothing from `common/`.

**How layers behave.** Publishing a layer creates a new numbered version; a version is never
changed afterwards. A function runs the layer version named in its configuration and keeps
running it, whatever is published later, until the function's configuration is changed to name
another version. This account's Lambda service stores layer versions and each function's
configuration but does not unpack layers into the function's file system, so every handler starts
with `runtime.layers.load()`, which fetches the versions the function is configured with and puts
them on the import path. The effect is the same: the function runs exactly the configured version.

**Keeping functions on one version.** Two functions on different versions of `mf-common` run
different pricing rules, different rounding, different clients. `infra/functions.yaml` records
the `layer_version` of every function, and `feedctl verify` (rule `H1-layer-pins`) fails when
they are not all the same. The only accepted exception is a rollout in progress, recorded in
`infra/rollout.yaml` with the version it moves from, the version it moves to and the functions
already moved; while that record is there, `verify` checks each function against it instead.
A rollout that is finished, or given up, leaves `rollout: null`.

**One client factory.** `common/clients.py` builds every AWS client: one endpoint and timeout
configuration, one retry budget, the hooks for fault drills (`adr/0006-fault-drills.md`) and
production limits (`common/parity.py`), and a retry for the one answer of this account's
credential guard that the SDK would not retry (a 403 when the guard was too busy to check a
function's session). `feedctl verify` (rule `H1-client-factory`) rejects a
client built anywhere else in `services/`, `common/`, `tools/` or `bin/`.

**Consequences.**
- A change in `common/` reaches a function only when a new layer version has been published
  and that function has been configured with it. `docs/runbooks/deploy.md` says how deploys do
  both and what they record.
- What a function actually runs is visible in its configuration
  (`aws lambda get-function-configuration --function-name mf-catalog --query Layers`) and in the
  layer version's `CodeSha256`.
