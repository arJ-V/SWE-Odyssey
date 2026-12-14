# ADR 0007: v2 modules; the v1 family is deprecated

Status: accepted (2025-06)

## Context

The v1 modules (`bucket/v1.4`, `queue/v1.2`, `topic/v1.1`) predate the catalog. Callers pass names and
tags in, so names follow whatever the caller chose, and every caller has to remember the tag set.
The v1 bucket sets versioning, encryption and lifecycle on the `aws_s3_bucket` resource itself, which
the AWS provider has deprecated in favour of standalone resources; mixing the two styles on one
bucket makes plans that never settle. The v1 queue derives its names from the region.

## Decision

- v2 modules take the stack's context (`modules/context/v1.0`) and a `purpose`, and compute both the
  name (`<name_prefix>-<purpose>`, buckets with `-<account id>`, dead-letter queues `<queue>-dlq`) and
  the tags. They take no names.
- v2 resources are `<type>.this`. The v2 bucket manages versioning, encryption, the public access block
  and the lifecycle as standalone resources, and always manages the lifecycle configuration (it
  aborts incomplete multipart uploads; `expire_days` adds an expiry rule).
- The v1 family is marked `deprecated` in `modules/registry.lock`. Existing callers keep working and
  warn on every verify; new stacks use v2.

## Consequences

Moving an existing stack from v1 to v2 changes resource addresses and, unless names are carried over,
names; neither may recreate anything (ADR 0003). Until every caller has moved, the v1 directories stay
published.
