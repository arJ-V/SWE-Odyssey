# Architecture

## The account

Everything runs in one AWS account (`000000000000`), region `us-east-1`. Environments are separated
by name and by state, not by account: a resource's name and its `env` tag say which environment it
belongs to.

## Environments and services

`catalog/environments.yaml` lists the environments in the order changes roll out (`dev`, then
`prod`) and whether each is protected. `catalog/services.yaml` lists the services, their owning team,
their tier and the environments they run in. Six services own infrastructure:

| Service | Owner | What it owns |
|---|---|---|
| platform | team-platform | the alerts topic and the release marker parameter of each environment |
| payments | team-payments | payment events queue, the payments ledger table, merchant statements, the worker role |
| notify | team-messaging | the fan-out topic and the outbound delivery queue |
| search | team-discovery | the reindex queue and index snapshots |
| billing-export | team-finance | export files and the writer role |
| audit | team-security | the audit log archive (prod only) |

## Stacks

A stack is the infrastructure of one service in one environment: `stacks/<env>/<service>/`. Each
stack has its own state. `terraform.tf` pins OpenTofu and the AWS provider and declares the inputs
planectl passes (`env`, `service`, `settings`); `main.tf` calls house modules; `stack.yaml` names
the environment and service, the stacks whose outputs this one reads (`after`), and the settings
that differ between environments. Stacks declare no resources themselves (ADR 0001).

## Modules

House modules live in `modules/<name>/<version>/` and are published in `modules/registry.lock`
(ADR 0001). The v2 family (`bucket`, `queue`, `topic`, `table`, `role`, `param`) names and tags
everything from the stack's context (`modules/context/v1.0`); the v1 family (`bucket`, `queue`,
`topic`) is deprecated (ADR 0007). `modules/remote/v1.0` reads another stack's outputs (ADR 0004).

## State

OpenTofu state is kept in the S3 bucket `tp-tfstate` (versioned) and locked in the DynamoDB table
`tp-tflock`; planectl computes each stack's backend configuration (ADR 0004). Both are created by the
`bootstrap` deploy component, not by OpenTofu. State changes other than applies are migrations
(ADR 0006).

## A change, end to end

1. Edit a stack or a module (a module change is a new version: ADR 0001).
2. `bin/planectl verify`: the static rules, then a plan of every stack your change affects, the policy
   gate on each plan, the no-destroy gate in protected environments, and the state checks.
3. `python3 deploy/deploy.py --component stacks` (or `bin/planectl apply ... --approve`): pending
   migrations run first; then the affected stacks are planned, checked and applied, environment by
   environment in catalog order, the platform stack of each environment first.
4. Every apply sends a record of what it changed to the SQS queue `tp-apply-journal` (security's
   audit trail) and records the state versions it wrote (ADR 0006).

## Tooling

`bin/planectl` wraps `tofu` (OpenTofu 1.8.5) and `conftest`. The legacy wrapper
`tools/legacy/tfwrap.sh` predates it and is kept only for the old CI image.

## Services added since

The catalog has grown beyond the six services above. Each of these runs in dev and prod, on v2 modules
only, with one `main.tf` shared by both environments and its differences in `stack.yaml`. Each has a
service page in `docs/services/` and an on-call runbook in `docs/runbooks/service-<name>.md`.

| Service | Owner | Tier | What it owns |
|---|---|---|---|
| pricing | team-pricing | 1 | list prices, membership plans, promotions, price lists; the price-change topic; the rule-set version |
| identity | team-identity | 1 | accounts, sessions, verifications; the account-events topic; membership entitlements from pricing's plans |
| checkout | team-commerce | 1 | carts, orders, idempotency keys; the receipts bucket; the order-events topic |
| media | team-content | 2 | merchants' images and videos and their renditions; the asset index; upload notifications to the processor |
| fraud | team-risk | 1 | scores, rules, the block list, velocity counters, review cases; the decisions topic; its configuration tree |
| reconciliation | team-finance | 1 | runs, settlements, matches, breaks; the reports bucket; the run-events topic |
| email | team-engagement | 2 | digests, preferences, suppressions, sends; the digest queue on notify's topic; the feedback topic |

Service pages for the six original services are in the same directory: `docs/services/platform.md`,
`payments.md`, `notify.md`, `search.md`, `billing-export.md`, `audit.md`.

## Cross-stack reads

A stack reads another's outputs only through `modules/remote/v1.0`, in its own environment, with the
read stack under `after` (ADR 0004). The outputs a stack's readers use are an interface (ADR 0014). Today
the reads are, in both environments:

| Reader | Reads | Outputs used | What for |
|---|---|---|---|
| identity | pricing | the plans table's ARN and name | the entitlements role's grant, and the plans-table parameter |
| checkout | pricing | the prices and promotions tables' ARNs, the rule-set parameter's ARN | the API role's grants |
| fraud | payments | the ledger table's ARN | the scorer's, review's and chargebacks' grants; the configuration tree |
| reconciliation | payments | the ledger table's ARN, the statements bucket's name | the matcher's and reviewer's grants |
| email | notify | the fan-out topic's ARN | the digest queue's subscription |

`bin/planectl graph` prints the current reads from the code; `bin/planectl graph --readers
<env>/<service>` answers "who would a change to this stack's outputs break". The table above is a
summary and may lag; the graph does not.

## Module versions

`modules/registry.lock` is the record (ADR 0013). At the time of writing:

| Module | Current | Deprecated | Notes |
|---|---|---|---|
| `context` | v1.0 | | every stack's `module "ctx"` |
| `remote` | v1.0 | | the only way to read another stack |
| `bucket` | v2.0 | v1.4 | |
| `bucket-notification` | v1.0 | | one notification configuration per bucket |
| `queue` | v2.1 | v1.2 | |
| `fifo-queue` | v1.0 | | FIFO queue with a mandatory FIFO dead-letter queue; no caller yet |
| `topic` | v2.0, v2.1 | v1.1 | v2.1 takes a data class and encrypts sensitive topics |
| `table` | v2.0 | | |
| `role` | v2.0 | | ADR 0018 |
| `param` | v2.0, v2.1 | | v2.0: the writer owns the value; v2.1: the repository does (ADR 0019) |
| `ssm-tree` | v1.0 | | a set of parameters under one path |
| `lambda-function` | v1.0 | | ADR 0020; no caller yet |

Modules with a README (`modules/<name>/<version>/README.md`) explain their inputs, their resource
addresses and when to use them rather than a sibling version.

## The policy gate today

Seventeen rules, in `policies/*.rego`, each with tests in `policies/tests/`: tags (`TAG-001`, `TAG-002`),
names (`NAME-001`, `SSM-NAME-001`), buckets (`S3-PAB-001`, `S3-LIFE-001`, `S3-LIFE-002`), queues
(`SQS-SSE-001`, `SQS-DLQ-001`), topics (`SNS-SSE-001`), parameters (`SSM-SEC-001`), IAM (`IAM-001`,
`IAM-002`, `IAM-003`), keys (`KMS-ROT-001`) and data classes (`DATA-001`, `DATA-002`). The table of what
each checks and why is `policies/README.md`. Rules judge what a plan creates or updates; what the plan
leaves alone is judged at its next change. No rule names an environment or a service: what differs comes
from the catalog (owner, tier) and the stack (env, service).

## Report commands

Besides plan, apply and verify, planectl has six commands that report and change nothing
(`planectl/commands/`, `docs/runbooks/planectl-commands.md`): `env diff` and `graph` and `waivers
expiring` read only the repository; `inventory`, `drift` and `keys report` read state objects and the
account. Reports are kept out of the repository: it describes what we intend to run, not what a report
saw on one day.

## Shared limits of the account

Environments share one account, so they also share its limits: Lambda's concurrency pool, API rate
limits, service quotas. A runaway in one environment, or in a service outside this repository, can
throttle every other (`docs/postmortems/2025-11-18-runaway-import-function.md`). The house answers are
ceilings in code: concurrency limits for functions (ADR 0020), dead-letter queues for paged services
(ADR 0017), and alarms on the age of the oldest message.

## Process

How the team runs the repository, beyond the mechanisms above:

| Subject | Where |
|---|---|
| Who reviews what, and what a review contains | `docs/runbooks/reviews.md` |
| Releases, release windows, the release markers | `docs/runbooks/releases.md`, ADR 0015 |
| Incidents and postmortems | ADR 0016, `docs/runbooks/incident-response.md`, `docs/runbooks/postmortems.md`, `docs/postmortems/` |
| When deploys are blocked | `docs/runbooks/deploy-blocked.md` |
| State locks | `docs/runbooks/state-locks.md` |
| Provider and OpenTofu upgrades | `docs/runbooks/provider-upgrades.md` |
| Catalog changes, tiers, cost tags | `docs/runbooks/catalog-changes.md`, ADR 0017, ADR 0010 |
| IAM grants, parameters, functions | ADR 0018, `docs/runbooks/iam-grants.md`; ADR 0019; ADR 0020, `docs/runbooks/lambda-functions.md` |
| Data classes | ADR 0011, `policies/README.md` |
| Removing resources | `docs/runbooks/deleting-resources.md` |
| Module lifecycle and waiver expiry | ADR 0013, ADR 0012 |
| Words used in all of the above | `docs/glossary.md` |
