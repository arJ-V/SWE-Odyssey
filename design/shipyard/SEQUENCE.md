# shipyard

<!-- sequence: shipyard | ticket prefix: SY | tool: shipctl -->

| | |
|---|---|
| Sequence id | `shipyard` |
| Ticket prefix | `SY` |
| Tool | `shipctl` |
| LocalStack services | `apigateway,cloudformation,dynamodb,events,iam,lambda,logs,s3,secretsmanager,sqs,ssm,sts` |
| Time budget | 1800 s per ticket |

An internal platform that releases four small services. The product under test is the deploy
tool itself: `shipctl` and its control plane. Every ticket changes how releases work, so each one
adds procedure that every later release must follow. The sequence makes deploys reliable, adds
canaries, rollback, typed configuration and dependency ordering, removes a legacy push path,
and ends with drift detection that has to understand all of it.

## Components at the base

| Component | Resources | Role |
|---|---|---|
| `artifacts` | S3 `sy-artifacts` | Deterministic zips with checksums |
| `control` | DynamoDB `releases` (PK `service`, SK `release_id`), `locks` (PK `service`, TTL attribute) | Release records and deploy mutex |
| `services` | Lambdas `svc-cart`, `svc-pricing`, `svc-search`, `svc-notify`, each with alias `live` | The things being released |
| `edge` | REST API `EdgeAPI` (stage `prod`) with one route per service, integrations through a stage variable | Front door |
| `config` | SSM parameters `/shipyard/<svc>/<env>/config/*`, secrets `shipyard/<svc>/<name>` | Service configuration |
| `events` | EventBridge bus `sy-events`, SQS `sy-release-log` | Release events |
| `shared_infra` | CloudFormation stack `sy-base` (bus, log queue, artifact bucket policy) | Shared resources |

`svc-notify` is still released by the legacy path: `shipctl push --force` updates `$LATEST` and
its `EdgeAPI` route points at the unqualified function.

Operator scripts in `tools/`: `call_service.py`, `seed.py`. Seed: three releases per service.

## House mechanisms (build into the base)

- **H1 Release manifest.** `services/<svc>/release.yaml` declares runtime, handler, required
  config keys, secrets, a health check (payload and expected result) and, later, dependencies.
  `shipctl verify` fails on a service without one or with an undeclared config read.
- **H2 Pipeline stages.** A deploy runs the stages listed in `pipeline/stages.yaml`, each
  implemented in `pipeline/stages/<name>.py` with `run()` and `rollback()`. On failure the
  completed stages' rollbacks run in reverse. `verify` fails on a stage without a rollback or a
  stage implemented but unlisted. Base stages: `build`, `publish`, `health`, `shift`, `record`.
- **H3 Config contract.** Before publishing, the pipeline checks that every required key exists
  for the target environment and records a hash of the resolved config in the release record.
  Services read config at start-up through `common/config.py`.
- **H4 Lock discipline.** A deploy holds the service's lock: an item with `owner` and
  `lease_until`, acquired conditionally. The documented rule is lease with heartbeat; the base
  implementation is simpler and SY-04 starts from that.
- **H5 Release record.** Every change to what is live is a release record with status, code
  hash, version number, config hash and stage results, and publishes `ReleaseChanged` on
  `sy-events` with a schema in `contracts/events/`.

`shipctl` subcommands at the base: `deploy <svc>`, `push --force <svc>`, `verify`, `status`,
`history`.

## Platform facts

| ID | Fact | Fallback if the emulator does not show it |
|---|---|---|
| P1 | After a function's code or configuration is updated it is not ready until `LastUpdateStatus` is `Successful`; publishing or updating again before that fails or captures the old state | Add a short artificial settle delay in the deploy helper under a test flag and treat as house rule |
| P2 | A published version is immutable and includes its environment variables; publishing unchanged code and configuration returns the existing version | None |
| P3 | An alias can route a weighted share to a second version | If weights are not honored, route in a tiny `router` shim Lambda owned by the platform |
| P4 | TTL deletion is lazy; an expired lock item can still be present | None |
| P5 | An API integration that names a function through a stage variable needs an invoke permission for each qualified function it can resolve to, and a stage change needs a new deployment | None |
| P6 | Updating a CloudFormation stack with nothing to change is an error, not a no-op | None |
| P7 | A secret has staged versions; `AWSPREVIOUS` holds the value before the last change | None |
| P8 | `PutEvents` reports failed entries in the response instead of raising | None |
| P9 | `GetParametersByPath` returns at most ten parameters per page | None |

## Chain

| ID | Kind | Title | Builds on |
|---|---|---|---|
| SY-01 | debug | Deploys fail at random and sometimes ship old configuration | base |
| SY-02 | feature | Canary stage | SY-01 |
| SY-03 | feature | Rollback | SY-01, SY-02 |
| SY-04 | debug | A crashed deploy blocks a service for good | SY-02 |
| SY-05 | change | Typed configuration with defaults | SY-03 |
| SY-06 | feature | Dependency-aware releases | SY-02, SY-05 |
| SY-07 | removal | Remove the legacy push path | SY-02, SY-03, SY-05 |
| SY-08 | incident | Live state no longer matches the last release | all |

Ticket specifications are in `tickets/`, one file per ticket.
