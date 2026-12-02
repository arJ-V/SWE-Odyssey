# ADR 0005: Retention is a class on the event type

Status: accepted

## Context

How long an audit event must be kept, and when it must be gone, depends on what it records, not
on which service wrote it or where it is stored.

## Decision

`policy/retention.yaml` defines retention classes as a number of seconds counted from the event's
own timestamp: `90d`, `1y`, `7y`. Every event type names its class in the taxonomy. `lakectl
verify` (rule `H5-policy`) fails a type whose class is not defined.

`policy/tenants.yaml` lists the tenants with their display name and the SHA-256 of their admin key.

## Consequences

One part can hold events of several classes, so "delete everything older than X" is not a
statement about objects.

Nothing enforces retention yet: no event has been removed from the lake because of its age.
