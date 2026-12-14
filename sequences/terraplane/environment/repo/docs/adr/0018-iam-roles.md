# ADR 0018: One role per job, granted named resources, in the stack of the service that runs the job

Status: accepted (2026-07)

## Context

`role/v2.0` (`modules/role/v2.0/main.tf`) has made every house role look the same since 2025: a name
from the context, a trust policy for a list of AWS service principals, and one inline policy per entry
of `policies`, each a list of Allow statements. What it does not say is how many roles a service should
have, what they may be granted, and where a grant to another service's resource belongs. The services
added in 2026 answered those questions three different ways, and the reviews of their first changes
spent most of their time on IAM.

The policy gate catches the worst grants: an action `*` or `<service>:*` on `*` (`IAM-001`,
`policies/iam.rego`) and `iam:PassRole` on anything but named roles of the same environment
(`IAM-002`, `IAM-003`, `policies/passrole.rego`). It cannot tell whether a role that may write a table
should only read it.

## Decision

- **One role per job.** A job is one thing that runs: a function, a task, a scheduled job, a pipeline
  step. Its role is `tp-<env>-<service>-<purpose>`, where the purpose names the job (`importer`,
  `scorer`, `digest-mailer`), not the permission (`reader`, `admin`). Two jobs never share a role, even
  when they need the same rights today: they stop needing the same rights the day one of them changes.
- **Grant what the job does, on what it does it to.** Actions are listed one by one; resources are the
  ARNs of the exact objects, taken from module outputs in the same stack (`module.events.arn`) or from
  the read stack's outputs through `modules/remote/v1.0` (ADR 0014). An object prefix (`<bucket
  arn>/receipts/*`) is a named resource; a wildcard over names (`tp-prod-*`) is not.
- **The grant lives in the stack of the service that runs the job.** A job that reads another service's
  table is granted it in its own stack, from the other stack's outputs; it is never given one of the
  other service's roles, and the other service's stack never names it. The owner of the table reviews
  the grant (ADR 0014: the reader is listed on the owner's service page).
- **Trust is a list of service principals.** House roles are assumed by AWS services
  (`lambda.amazonaws.com`, `ecs-tasks.amazonaws.com`, `events.amazonaws.com`), never by users or by
  other accounts. A person who needs to act as a job does not; they use their own access.
- **Passing a role names the role.** A job that starts another (EventBridge starting an ECS task, a
  pipeline creating a function) is granted `iam:PassRole` on that one role's ARN, of its own
  environment. The gate refuses anything else (`IAM-002`, `IAM-003`).
- **No role is granted another environment's objects.** A dev job granted a prod table is an incident,
  whatever the reason. Reads through `remote/v1.0` name `${var.env}`, and `after` refuses other
  environments (ADR 0004), so this only happens through a literal ARN, which review refuses.
- **Inline policies only.** `role/v2.0` attaches no managed policies, and house roles get none: an AWS
  managed policy grants far more than any one job needs, and changes when AWS changes it.

## Consequences

- A service has as many roles as it has jobs (fraud has four, email six). The roles are cheap, and the
  access tables on each service page (`docs/services/`) are one line per role and resource.
- `docs/runbooks/iam-grants.md` holds the review rules that the gate cannot check: write actions only
  where the job writes, deletes only where the job deletes, and the reader's own stack for every
  cross-service grant.
- `role/v2.0` cannot express conditions. Where a condition would narrow a grant (`iam:PassedToService`,
  `aws:SourceAccount`), the module that creates the job's resources does it (`modules/lambda-function/v1.0`
  limits its execution role's trust to this account), or the grant stays as narrow as ARNs make it.
- A job that is retired takes its role with it in the same change. A role with no job is removed, not
  kept "for later".

## Alternatives considered

- **One role per service**, with every job's rights. Rejected: the service's most dangerous job sets
  what all of them can do, and an access review cannot tell which job uses which right.
- **Customer-managed policies shared between roles.** Rejected: a shared policy is changed for one job
  and silently changes the others.
