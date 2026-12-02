What a teammate who knows this system would tell you before you start:

- Shared code reaches a function only through the layer. Publishing `mf-common` creates a new
  numbered version that never changes afterwards, and a function keeps running the version in
  its configuration until that configuration is changed. Fixing a file under `common/` changes
  nothing that runs until a version with the fix is published and every function is configured
  with it. Look at what is live: `aws lambda get-function-configuration --function-name
  mf-importer --query Layers` and `aws lambda list-layer-versions --layer-name mf-common`.
- The deploy tooling is the reason versions drift: every deploy run publishes a new version,
  whether or not `common/` changed, and configures only the functions that this run deploys
  with it, writing the number into `infra/functions.yaml`. Deploy one component and that
  function is alone on a new version.
- `feedctl verify` (rule H1-layer-pins) reads only the files: all `layer_version`s equal, or a
  rollout recorded in `infra/rollout.yaml` with `from_version`, `to_version` and the functions
  that are `done`. It cannot see whether the functions really run what the file says, so editing
  the numbers by hand satisfies the gate and fixes nothing.
- The rounding itself: the shared money module rounds half up, the promotion code brought its
  own half-even rounding. The API and the importer convert through the money module.
- The reference deploy can only run `deploy.py`, so whatever moves functions to the new version
  must also be reachable as a deploy component for `--all` to converge.
