# What a teammate would tell you first

- What should be live is the newest release record with status `succeeded` (any kind: deploy,
  import, rollback). It has the version, the code hash and the key of the release's snapshot in
  `sy-artifacts/snapshots/`; the snapshot has, for every config key, the layer its value came
  from and the text stored there, and the version id of every secret. `unchanged` and `failed`
  records describe nothing that is live.
- A config value is found in three layers (environment, `_default`, manifest default). Two
  states can resolve to the same values and the same hash and still differ in where a value
  comes from; comparing hashes or resolved values misses that. Compare per key, per layer.
- Rollback already knows how to put parameters back into their layers and how to move a
  secret's `AWSCURRENT` label back to a version id without writing a new secret version
  (`pipeline/rollback.py`). Redeploying the service is not a repair: it would publish a new
  version from whatever the parameters say now.
- A deploy in progress holds the service's lock with a valid lease (`pipeline/lock.py`), and its
  canary puts weights on the alias on purpose. Anything that changes what is live has to hold
  the lock itself; if it cannot get it, a deploy is running and must be left alone.
- Alias changes go through `common/lambda_ops.py` from code under `pipeline/`, release records
  through `pipeline/records.py`, the lock through `pipeline/lock.py` (gate rules H4 and H5).
- CloudFormation refuses an update that changes nothing with a `ValidationError` ("No updates
  are to be performed"); that is an error from the API, not a no-op. `UsePreviousTemplate` is
  not available here: pass the template body. The stack's intended parameters are in
  `infra/sy-base.params.yaml`.
- A command is a module in `cli/`; read commands take `--json`.
