# Service: platform

| | |
|---|---|
| Owner | `team-platform` (catalog: `catalog/services.yaml`) |
| Tier | 0: every other service depends on it |
| Environments | dev, prod |
| Stacks | `stacks/dev/platform/`, `stacks/prod/platform/` (one `main.tf`, no settings) |
| Reads | nothing of another stack |
| Read by | nothing in this repository at the moment; alerting and the release pipeline read its outputs |
| On-call rules | `docs/runbooks/incident-response.md`, `docs/runbooks/deploy-blocked.md`, `docs/runbooks/state-locks.md` |

The platform service is the shared infrastructure of each environment that is not any product team's:
the topic alerts are published on, and the release marker. It is also the team that owns this
repository's tooling (`planectl`, the gate, the house modules, the policies, the deploy), which is not
infrastructure in a stack and is described in `docs/architecture.md`.

## What the stack owns

| Module call | Module | Resource | Name |
|---|---|---|---|
| `alerts` | `topic/v2.0` | SNS topic | `tp-<env>-platform-alerts` |
| `release` | `param/v2.0` | SSM parameter, value owned by the release pipeline | `/tp/<env>/platform/release` |

### The alerts topic

Alarms of every service publish to their environment's alerts topic, and the paging and chat-ops
integrations subscribe to it, outside this repository. A message names the alarm, the service (from the
alarm's tags) and the state change. Routing to the right team is done by the integration from the
`service` and `owner` tags of the alarm's resource (ADR 0010), which is one reason a service is never
renamed.

### The release marker

`/tp/<env>/platform/release` names the release the environment's stacks were last fully deployed from
(ADR 0015). The stack creates it with a placeholder; the `release` deploy component writes it at the end
of every deploy that gets that far (`deploy/components/release.py`). `param/v2.0` leaves the value alone
after creation (`modules/param/v2.0/main.tf`), so a plan of the platform stack never shows it.

### Data classes

| Store | Class | Why |
|---|---|---|
| alerts topic | internal | alarm names and resource names, no customer data |
| release marker | internal | a release name |

## Apply order

Each environment's platform stack applies first in that environment, before any other stack, whatever
`after` says (ADR 0004, `planectl/stacks.py`). A failure of the platform stack's apply stops the rest of
that environment's deploy, because every other stack waits for it. Changes to the platform stack are
therefore small, planned in both environments in review, and applied outside the release window when they
can be (`docs/runbooks/releases.md`).

## What else the platform owns that is not in a stack

| Object | Created by | Why not OpenTofu |
|---|---|---|
| `tp-tfstate` (state bucket, versioned) | `deploy/components/bootstrap.py` | OpenTofu's own state cannot live in a stack it manages |
| `tp-tflock` (lock table) | `deploy/components/bootstrap.py` | the same; `docs/runbooks/state-locks.md` |
| `tp-apply-journal` (apply journal queue) | `deploy/components/bootstrap.py` | security's audit trail; the deploy role may only send to it |
| `tp-deploy-events` (chat-ops notifications) | `deploy/components/stacks.py`, once, after the first full deploy | created after every stack exists |

These are billed to team-platform (ADR 0010) and changed only by changes to the deploy components,
reviewed by team-platform.

## Interfaces

| Output | Read by | What for |
|---|---|---|
| `alerts_topic_arn` | alarms in services' pipelines | where to publish |
| `release_parameter` | the release pipeline, dashboards | the marker's name |

A stack that needs either reads it through `modules/remote/v1.0` and lists `<env>/platform` under `after`
(ADR 0014), even though the platform applies first anyway: `after` documents the dependency and lets
`H4-state-layout` check it.

## Changing the stack

- **Everything here is tier 0.** A change is planned in both environments in its review, and read by a
  second member of team-platform.
- **The release marker stays on `param/v2.0`.** On `param/v2.1` the repository would own the value and
  every apply would set it back (ADR 0015, ADR 0019).
- **The alerts topic is never replaced.** Every alarm in the account holds its ARN.
- **New shared pieces** (a resource every service in an environment uses) go here, each in its own
  change with an ADR when it is a new kind of shared piece.

## History

- The platform stacks were created with the v2 modules (ADR 0007), as the first stacks to use the
  context module's names.
- The release parameter has existed since the platform stacks were created, but the old release job
  wrote it when a release started. After the 2025 incidents in which nobody could say which release ran
  where, ADR 0015 moved the write to the end of the deploy.
