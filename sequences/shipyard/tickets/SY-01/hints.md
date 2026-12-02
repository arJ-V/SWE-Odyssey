# What a teammate would tell you first

- After `update_function_code` or `update_function_configuration`, a function is busy for a
  moment (`LastUpdateStatus` is `InProgress`); a second update in that window is refused with
  `ResourceConflictException`. How long the window lasts depends on the size of the artifact
  and on load, so pausing for a fixed time is not enough: wait until `LastUpdateStatus` is
  `Successful` before the next call. `common/lambda_ops.py` already has a `wait_ready`.
- A published Lambda version is frozen: it keeps the code *and the environment variables* that
  `$LATEST` had at the moment it was published. Our configuration travels in the environment
  (`SY_CONFIG`, `SY_CONFIG_HASH`), so a version has to be published after both the code and the
  configuration are in place. `update_function_code(Publish=True)` publishes straight away.
- Publishing when `$LATEST` has not changed since the last version returns that same version;
  it does not create a new one. `publish_version` can also be told which code hash it is
  expected to publish.
- A deploy is the stages in `pipeline/stages.yaml`, each a module with `run` and `rollback`.
  When a stage raises, only the stages that completed before it are rolled back. A stage that
  wants to check the new build must invoke the version it just published, not the `live` alias,
  which still points at the old one until `shift`.
- Anything under `common/` is packaged into every service, so changing it changes every
  service's artifact; `python3 deploy/deploy.py --component services` releases them all.
