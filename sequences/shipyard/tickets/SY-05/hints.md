# What a teammate would tell you first

- A manifest is part of the service's artifact, and so is everything in `common/`: changing
  either changes the code hash of the services involved, and they have to be released again
  (`python3 deploy/deploy.py --component config --component services`; `svc-notify` goes through
  the legacy push in that component).
- The gate reads manifests itself (`H1-release-manifest` checks declared keys against what the
  code reads, `H3-config-contract` checks starting values in `config/parameters.yaml`); both
  rules assume `config` is a list of names today.
- The pipeline resolves configuration in the `publish` stage, before it touches Lambda, puts the
  result in the version's environment as `SY_CONFIG` (JSON) with `SY_CONFIG_HASH`, and services
  read it with `common/config.py`. JSON keeps numbers and booleans, so parsing in the pipeline
  is enough for services to receive typed values. The hash today is taken over the values in
  manifest order.
- `GetParametersByPath` returns at most ten parameters per call and a `NextToken` for the rest;
  asking for more per page is refused. `svc-search` will have more than ten parameters under one
  path.
- Since rollback exists, every successful release stores a snapshot of its resolved
  configuration in `sy-artifacts/snapshots/`, and rollback writes those values back. The
  snapshot today has values only; to put a value back in the right layer (or to know that it
  was a default and must not be written anywhere) the snapshot has to say where each value came
  from. `tools/seed.py` writes snapshots too.
- `config/parameters.yaml` is applied by the `config` component, which treats each top-level
  section as a layer name in the parameter path and never overwrites or deletes an existing
  parameter.
