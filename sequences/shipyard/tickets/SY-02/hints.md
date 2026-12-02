# What a teammate would tell you first

- A deploy is the list in `pipeline/stages.yaml`; a stage is `pipeline/stages/<name>.py` with
  `run(ctx)` and `rollback(ctx)`. The gate (`H2-pipeline-stages`) refuses a stage module that
  is not listed, a listed stage without a module, and a stage without `rollback`. When a stage
  raises, the runner rolls back only the stages that completed before it, so a stage that
  fails halfway has to clean up after itself before it raises.
- An alias can send a share of its calls to a second version (`AdditionalVersionWeights`), and
  the split is random per call. Here the control plane refuses to add weights to an existing
  alias with `update_alias`; `lambda_ops.set_alias_weights` replaces the alias instead, and
  `lambda_ops.set_alias` (all traffic to one version) clears weights. Alias calls go through
  `common/lambda_ops.py` only (`H4-lock-discipline`).
- To know which version answered a call made through the alias, use the `ExecutedVersion` of
  the invoke response, or have the service put `context.function_version` in its health answer.
  `common/` is packaged into every service, so changing it means releasing all of them
  (`python3 deploy/deploy.py --component services`).
- Events are checked against `contracts/events/<DetailType>.v<N>.json` before they are sent,
  and a status that is not in the contract's enum is refused. Published contracts are frozen:
  new values mean a new version file, and `events.publish(..., version=2)`. The gate
  (`H5-records-and-events`) wants the file to pin `schema_version` to its own number.
- Release records are written through `pipeline/records.py`; a new field is just a new key.
