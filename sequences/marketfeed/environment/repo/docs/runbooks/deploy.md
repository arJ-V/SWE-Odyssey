# Runbook: shipping a change

Everything ships through `deploy/deploy.py` (or `feedctl deploy`, which calls it).

```sh
python3 deploy/deploy.py --list
python3 deploy/deploy.py --all
python3 deploy/deploy.py --component importer --component projector
```

Components are idempotent and run in their `ORDER`. Code uploaded any other way, and resources
changed by hand, are overwritten by the next deploy and are flagged by review tooling, which
compares what runs with what the repository builds.

## What a deploy does to functions and the layer

- A function is created or updated from its entry in `infra/functions.yaml`: the package is built
  from its `source` directory plus `runtime/`, the role gets the policy in `iam/<role>.json`.
- Each deploy run publishes `common/` as a new version of `mf-common`, once, and configures the
  functions it deploys with that version. It writes the version into the function's
  `layer_version` in `infra/functions.yaml`, so the file always says what each function was last
  configured with.
- `feedctl verify` then holds you to `adr/0002-shared-layer.md`: every function on the same
  layer version, or a rollout recorded in `infra/rollout.yaml`.

## Before calling a change done

1. `feedctl verify` exits 0.
2. The change is deployed and you have exercised it against the running system.
3. For anything that writes to DynamoDB in volume: run it once under a fault drill
   (`fault-drills.md`).

## Looking at what runs

```sh
aws lambda get-function-configuration --function-name mf-importer --query '[CodeSha256, Layers]'
aws lambda list-layer-versions --layer-name mf-common --query 'LayerVersions[].Version'
python3 tools/tail_logs.py mf-importer --minutes 10
```
