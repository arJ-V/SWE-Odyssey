# Service: billing-export

| | |
|---|---|
| Owner | `team-finance` (catalog: `catalog/services.yaml`; team-finance also owns reconciliation) |
| Tier | 2: a late export delays finance's books by a day, not a payment |
| Environments | dev, prod |
| Stacks | `stacks/dev/billing-export/`, `stacks/prod/billing-export/` (one `main.tf`, settings in `stack.yaml`) |
| Reads | nothing of another stack |
| Read by | nothing in this repository; the export job's pipeline reads the outputs at deploy time |
| On-call rules | team-finance's runbooks; this page for the infrastructure |

Billing-export produces the nightly files the finance systems import: one export per night of what
customers and merchants were billed, in the format the general ledger software reads. Finance's
accountants and the external accounting firm work from these files; they are not the record of money
(payments' ledger is), but they are what the books are closed from.

## What the stack owns

| Module call | Module | Resource | Name |
|---|---|---|---|
| `files` | `bucket/v2.0` | S3 bucket, unversioned, with an expiry rule | `tp-<env>-billing-export-files-<account id>` |
| `writer` | `role/v2.0` | IAM role, policy `exports`, trusted by Lambda | `tp-<env>-billing-export-writer` |

The bucket's expiry is a setting (`files_expire_days` in `stack.yaml`): short in dev, where the files
are test output, and in prod long enough to cover a financial year and its audit.

### Data

- **files**: one object per night and export kind, under a dated prefix. The export job writes each file
  once; a rerun of a night writes a new object with a rerun suffix rather than overwriting, so the bucket
  needs no versioning to keep what finance already imported. The finance systems read the files through
  a transfer job of theirs, outside this repository.

### Data classes

| Store | Class | Why |
|---|---|---|
| `files` | confidential | amounts billed per merchant and customer account |

`bucket/v2.0` takes no class (ADR 0011); the class is stated here.

## How an export runs

1. The export job (a Lambda function running as `tp-<env>-billing-export-writer`, deployed by
   team-finance's pipeline) starts on a nightly schedule after the billing system has closed the day.
2. It reads the day's billing records from the billing system, outside this repository, and renders
   the export files.
3. It writes each file to the bucket (`s3:PutObject` on the bucket's objects) and records in the file's
   metadata the row count and checksum the importer checks.

## Interfaces

| Output | Read by | What for |
|---|---|---|
| `files_bucket` | the export job's and the finance transfer job's configuration | where files are written and picked up |
| `writer_role_arn` | the export job's pipeline | the role the function runs as |

No stack reads billing-export's outputs.

## Access

Grants in this repository:

| Role | May | On |
|---|---|---|
| `writer` | put objects | `files` (every object) |

This repository grants the writer additions only, no reads, lists or deletes of the files. A rerun
therefore writes new objects, and a bad file is removed by finance through the expiry or a reviewed request, not by the job.

## Changing the stack

- **The writer's policy name is part of its address.** A rename deletes one inline policy and creates
  another; in prod the delete needs a waiver (ADR 0003), and it has caused an incident
  (`docs/postmortems/2025-08-27-waiver-expired-mid-release.md`). Rename only with a reason.
- **Shortening the expiry in prod** is reviewed with finance's controller: it removes files the audit may
  ask for.
- **New grants for the writer** follow ADR 0018: what the job does, on what it does it to.
- **A second export job** gets its own role, never a share of the writer's.

## Cost and capacity

Small: a few files a night, a few megabytes each, kept for the expiry period. The function runs minutes
a night.

## History

- Exports were e-mailed spreadsheets until the finance systems gained an import; the bucket replaced the
  e-mail.
- The writer's inline policy was renamed from a generic name to `exports` in 2025, the change behind
  the waiver incident linked above.
