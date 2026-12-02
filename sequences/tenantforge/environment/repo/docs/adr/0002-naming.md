# ADR 0002: tenant ids and names

Status: accepted

## Decision

A tenant id is 12 lowercase base32 characters (`a-z`, `2-7`). It never changes and is never reused
for another customer.

Every per-tenant name is either `t-<id>-<purpose>` (queues, API keys), `tf-<id>-<purpose>` (IAM
roles, which share a namespace with the platform's own `tf-` roles) or a path that contains the id
(`/tf/tenants/<id>/...` parameters, `tf/<id>/...` secrets, `TENANT#<id>` data keys).

All of them are built in `tenancy/names.py`. `tfctl verify` fails on a per-tenant name assembled
anywhere else.

## Why

An operator must be able to tell from a resource which tenant owns it, and an IAM resource pattern
for one tenant must be writable. When names were formatted inline, two call sites disagreed about
the dead-letter queue's suffix for a month.
