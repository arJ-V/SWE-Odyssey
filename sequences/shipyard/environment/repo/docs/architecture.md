# Architecture

```
            EdgeAPI (REST, stage prod)
   /cart      /pricing     /search      /notify
     |            |            |            |
 svc-cart:live  svc-pricing:live  svc-search:live   svc-notify ($LATEST, legacy)
     |
  version N  <-- published by the pipeline from an artifact in s3://sy-artifacts/builds/
```

## What a release is

A service is a Lambda function. A release is a *numbered version* of that function plus the
`live` alias pointing at it. The pipeline never edits what is live in place: it builds an
artifact, publishes a new version from it, checks the version, and then moves the alias. The
version number, the code hash and the configuration hash go into the release record.

`svc-notify` is the exception. It is still released with `shipctl push --force`, which
overwrites the function in place; its route invokes the function directly. It has no alias and
no release records.

## Control plane

| Resource | What it holds |
|---|---|
| S3 `sy-artifacts` | `builds/<service>/<sha256>.zip`: every artifact ever released, by checksum |
| DynamoDB `releases` | one item per release attempt (`service`, `release_id`); see `release-records.md` |
| DynamoDB `locks` | the deploy lock, one item per service being deployed |
| EventBridge bus `sy-events` | `ReleaseChanged` and the platform's other events |
| SQS `sy-release-log` | every event on the bus, kept for audit (rule `sy-release-log`) |
| CloudFormation stack `sy-base` | the bus, the queue and the artifact bucket policy (`infra/`) |
| SSM `/shipyard/<service>/<env>/config/*` | configuration values |
| Secrets Manager `shipyard/<service>/<name>` | secrets |

`shipctl` runs the pipeline in the operator's own session, with the operator's credentials;
there is no deploy server. `pipeline/settings.yaml` names the tables, the bucket, the bus and
the environment (`prod`).

## A deploy

`pipeline/runner.py` takes the service's lock, writes the release record as `in_progress`, and
runs the stages listed in `pipeline/stages.yaml`:

1. `build` packages the service and stores the artifact under its checksum.
2. `publish` checks the configuration contract and publishes a new function version.
3. `health` runs the health check the manifest declares.
4. `shift` moves the `live` alias.
5. `record` finalises the release record and publishes `ReleaseChanged`.

If a stage fails, the stages before it are rolled back in reverse order, the record becomes
`failed` with the stage's name, and `ReleaseChanged` says so.

## Configuration

A manifest lists the configuration keys the service reads. At release time the pipeline
resolves them from SSM for the target environment, refuses to go on if one is missing, and
puts the resolved values and their hash into the version's environment (`SY_CONFIG`,
`SY_CONFIG_HASH`). A running version therefore has exactly the configuration it was released
with. Secrets are different: they never enter the environment; a service fetches the current
value when a container starts.

## Where to read more

- `docs/adr/` records each rule the gate enforces and why it exists.
- `docs/runbooks/` has the procedures for releasing, for a failed deploy, for changing
  configuration, for a stuck lock and for a new environment.
- `docs/release-records.md` describes the release record and the events.
