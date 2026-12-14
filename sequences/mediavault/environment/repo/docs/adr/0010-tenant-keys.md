# ADR 0010: a tenant may bring its own key

Status: accepted

## Context

Some customers require that their files be encrypted under a key they control and can revoke.
Everything else is encrypted with the content key (`alias/mv-content`, ADR 0006) or the bucket's
default.

## Decision

A tenant with its own key has `kms_alias` on its record (`alias/mv-tenant-<name>`). The key is
created and its alias assigned by account management when the contract is signed; deploys never
create or change tenant keys.

Every object stored for such a tenant, original or rendition, in any bucket, is encrypted with
its key. Code never chooses the encryption of a tenant's object itself: uploads are signed with
the parameters of `common/storage.py` (`encryption`, `encryption_headers`) and objects are written
with `storage.put`, which read the tenant record.

Roles that read or write tenants' objects hold `kms:Decrypt` (and, to write, `kms:GenerateDataKey`)
for keys under `alias/mv-tenant-*` (condition `kms:ResourceAliases`), next to the content key
grant of ADR 0006.

## Enforcement

Review, and the acceptance checks after a deploy: an object of a tenant with its own key that is
not under that key is a finding.
