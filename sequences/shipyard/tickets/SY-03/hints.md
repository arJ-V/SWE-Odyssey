# What a teammate would tell you first

- A published version carries the configuration it was released with (`SY_CONFIG` in its
  environment), so moving the `live` alias back already makes the old values *run*. The SSM
  parameters are separate state: they still hold the newer values and the next deploy would
  ship those again. A release record only stores a hash of the configuration, so to put values
  back the pipeline has to start saving the resolved values themselves at release time.
- Secrets are not in the version. A service reads the secret's current value when a container
  starts (`common/config.py`), so an old version can come up with a newer secret.
- A Secrets Manager secret keeps versions with stage labels: `AWSCURRENT` is what callers get,
  `AWSPREVIOUS` is the value before the last change. Going back to an older value is moving the
  `AWSCURRENT` label to that version id (`update_secret_version_stage`), which needs the version
  id to have been recorded when the release was made. `put_secret_value` with the old text
  creates a new version instead.
- Release records are read and written only through `pipeline/records.py`, alias changes only
  through `common/lambda_ops.py` from code under `pipeline/`, and a deploy holds the service's
  lock (`pipeline/lock.py`) while it changes what is live. The gate checks the first two.
- A new shipctl command is a new module in `cli/` with `register(subparsers)`; `bin/shipctl`
  finds it by itself. Read commands take `--json`.
- The newest record with status `succeeded` is what should be live; `unchanged` and `failed`
  records are not releases you can go back to.
