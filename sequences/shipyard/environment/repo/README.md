# shipyard

The internal release platform for four small services (`svc-cart`, `svc-pricing`, `svc-search`,
`svc-notify`). The product in this repository is the release tool itself: `bin/shipctl` and the
control plane it drives. The services are deliberately small; how they get to production is the
point.

Everything runs in one AWS account (region `us-east-1`, endpoint and credentials from the usual
`AWS_*` environment).

## Layout

```
bin/shipctl            the command-line tool (Python, no install step)
cli/                   one module per shipctl subcommand
pipeline/              the release pipeline: runner, stages, lock, release records, settings
  stages.yaml          the stages of a deploy, in order
  stages/<name>.py     one module per stage
common/                code shared by the services and the pipeline
services/<service>/    a service: handler, its modules and its release manifest (release.yaml)
contracts/events/      the contract of every event the platform publishes
config/                the configuration values and placeholder secrets an environment starts with
edge/routes.yaml       the routes of EdgeAPI
infra/                 the CloudFormation template and parameters of the shared stack
iam/<service>.json     each service's role policy
gate/                  the verify gate: gate/rules/<rule>.py
deploy/                deploy.py and the platform components (deploy/components/)
tools/                 operator scripts
docs/                  architecture, decisions (docs/adr/), runbooks (docs/runbooks/)
```

## The platform and a service release are two things

`python3 deploy/deploy.py --all` builds the platform: the artifact bucket, the shared stack, the
control tables, the event rule, configuration, the services and the API. Components live in
`deploy/components/`, run in `ORDER`, and converge to what the repository says
(`deploy.py --list`, `deploy.py --component <name>`). In a new environment the `services`
component creates each function together with its release history; in an existing one it
releases each service through the pipeline, exactly as `shipctl deploy` does.

`bin/shipctl deploy <service>` releases one service: it builds the artifact, publishes a
function version, checks it and moves the `live` alias. Every attempt leaves a release record.
`shipctl status` and `shipctl history <service>` show what is live and how it got there; add
`--json` to any read command for machine-readable output.

```sh
python3 deploy/deploy.py --all
bin/shipctl status
bin/shipctl deploy svc-cart
python3 tools/call_service.py cart items=3 unit=1250
python3 tools/call_service.py cart --info
bin/shipctl verify
```

## Packaging

A service's Lambda zip is its `services/<service>/` directory at the top level (so the handler
is `handler.handler`) plus the whole `common/` directory under its own name. The zip is
deterministic: the same files give the same bytes and so the same code hash. One rule builds
it everywhere, `support.package_service` in `deploy/support.py`; note that a change to anything
in `common/` changes every service's artifact.

## House rules

`bin/shipctl verify` checks the repository against the house rules and names each rule that is
broken and the file that breaks it. It reads the repository only. A change is not done until it
passes, and until what it changed is deployed from this repository with `deploy/deploy.py`.

The rules and their reasons are in `docs/adr/`. Start with `docs/architecture.md`.
