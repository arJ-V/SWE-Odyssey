# ADR 0008: Sealed values

Status: accepted (2025-03). Gate: C3-sealed.

## Decision

Secret values (endpoint signing secrets, stored responses that hold a secret, and any value a
customer may keep a credential in) are sealed at rest
with `pkg/sealbox`: AES-256-GCM under the deployment's sealing key (`RELAY_SEAL_KEY`), with
additional data that names where the value lives, `<table>/<tenant id>/<row id>`
(`sealbox.Seal(key, table, tenant, row, plaintext)`).

- The columns that hold sealed values are listed in `db/sealed.yaml`; every write to one passes a
  value produced by `sealbox.Seal`.
- A sealed value is never returned by a read rpc. The only time a secret leaves the system is the
  response of the call that creates it.
- Because the additional data names the table and the row, a sealed value opens only where it was
  sealed. Copying it to another row or table in SQL makes a value nobody can open: moving a secret
  means opening it and sealing it again in Go.
- Each endpoint has one signing secret, `endpoints.secret_sealed`, named by `secret_key_id`.

## Consequences

A database dump holds no usable secret, and a value cannot be moved to where it would be read for
something else.
