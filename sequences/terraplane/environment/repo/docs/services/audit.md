# Service: audit

| | |
|---|---|
| Owner | `team-security` (catalog: `catalog/services.yaml`) |
| Tier | 1: security. Audit pages at any hour |
| Environments | prod only |
| Stacks | `stacks/prod/audit/` |
| Reads | nothing of another stack |
| Read by | nothing in this repository; the archiver's pipeline reads the outputs at deploy time |
| On-call rules | team-security's runbooks; this page for the infrastructure |

Audit keeps the archive of audit logs: who did what, when, to which customer's data, across our
applications and our AWS account. Applications and the account's own trails ship their logs to a
collector; the archiver writes them to the archive in batches. Security reads the archive for
investigations, and exports a quarter of it at a time for the external auditors.

Audit runs in prod only. Dev's applications write audit events too, but they are test data and are not
archived; there is no dev archive to keep in step.

## What the stack owns

| Module call | Module | Resource | Name |
|---|---|---|---|
| `logs` | `bucket/v2.0` | S3 bucket, versioned, no expiry | `tp-prod-audit-logs-<account id>` |
| `writer` | `role/v2.0` | IAM role, policy `archive`, trusted by Lambda | `tp-prod-audit-writer` |

The bucket has no `expire_days`: audit logs are kept until security decides otherwise, and that decision
is a reviewed change to this stack, not a lifecycle setting someone forgot. The bucket module still
manages a lifecycle configuration with the rule that aborts incomplete multipart uploads (ADR 0007,
`S3-LIFE-002`). The stack has no settings (`settings: {}`).

### Data

- **logs**: one object per batch, under a prefix per source and day. Objects are written once and never
  changed; versioning means that an accidental overwrite or delete keeps the original as a previous
  version.

### Data classes

| Store | Class | Why |
|---|---|---|
| `logs` | confidential | identifies customers and staff, and what they did |

`bucket/v2.0` takes no class (ADR 0011); the class is stated here.

## Interfaces

| Output | Read by | What for |
|---|---|---|
| `logs_bucket` | the archiver's pipeline, security's export tooling | where batches are written and read |
| `writer_role_arn` | the archiver's pipeline | the role the function runs as |

## Access

Grants in this repository:

| Role | May | On |
|---|---|---|
| `writer` | put objects | `logs` (every object) |

The archiver can add batches and nothing else: no reads, no deletes. Security's investigators read the
archive with their own access, outside this repository's roles.

## Changing the stack

- **Nothing in the archive is deleted by a change to this stack.** The bucket is never replaced, emptied
  or given an expiry without a reviewed decision of team-security's lead; prod's no-destroy gate refuses
  a replacement (ADR 0003), and no waiver is granted for the archive.
- **Encryption changes are planned with security.** How the archive's objects are encrypted decides who
  can read them years from now. The archive was nearly lost once to a change in how it was encrypted
  (`docs/postmortems/2024-02-20-audit-key-scheduled-for-deletion.md`); any change to it is planned so
  that every object written before the change stays readable.
- **The writer stays write-only.** A read grant for the archiver is refused: the archiver has no reason
  to read what it wrote, and a compromised archiver must not be able to read the archive.
- **A dev stack is not added** without a decision of team-security: audit events from dev are test data.

## Cost and capacity

Storage grows steadily and is never removed: tens of gigabytes a month. Requests are batch writes and
the quarterly export's reads.

## History

- The archive used a customer-managed key in its tfwrap days; after the 2024 incident linked above it
  moved to a house bucket module and S3-managed encryption, with every older object copied under the new
  encryption before the old keys were retired.
- The archive is the only prod-only service in the catalog.
