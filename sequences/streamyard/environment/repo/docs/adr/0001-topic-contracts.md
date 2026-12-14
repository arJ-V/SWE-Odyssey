# ADR 0001: Topic contracts

Status: accepted (2025-08). Changelog at the end.

## Context

Checkout, payments and the kiosks produce the events our consumers land, and three teams read
what we land. A producer that changes a field's meaning without telling us breaks the dashboards
silently; a consumer that reads "whatever the latest schema is" breaks the day a producer
registers something new. We want every change to a contract to be visible in review, checked by
the registry before anything is written with it, and decodable by every consumer that exists.

## Decision

1. **Contracts are Avro schemas in the registry**, one subject per topic value
   (`<topic>-value`), in the Confluent wire format (magic byte, 4-byte schema id, body).
2. **The team's own subjects live in the repository**, one file per registered version:
   `schemas/<subject>/v1.avsc`, `v2.avsc`, ... The files are the history; a version is never
   edited after it is registered. `schemas/registry.lock` records each file's fingerprint (the
   sha256 of the schema's parsing canonical form).
3. **Owned subjects are FULL compatible.** Every version must be readable by the previous
   version's readers and must read the previous version's data. The registry enforces it; we set
   the level once per subject (ledger) and never lower it.
4. **New versions are registered by the release**, not by hand: `streamctl deploy --component
   schemas` registers the versions the registry lacks, in order, so the registry checks each
   against the one before. A refusal stops the deploy:

   ```
   check-schemas: orders.v2-value: v5 is not FULL-compatible with v4: <the registry's reasons>
   ```

5. **Enums.** Under FULL, an older reader must be able to read a newer writer's enum. A reader
   meeting a symbol it does not know can only fall back to the enum's own `default`; an enum
   without one makes any added symbol incompatible. So an enum gains a symbol only once the
   version before already gives the enum a default: first a version that adds `"default"` to the
   enum type, then a version that adds the symbol. Two versions, two files.
6. **Consumers decode through `codec.Reader[T]`** with the generated type of the contract
   (`gen/avro/<pkg>`, ADR 0016), whose reader schema is the latest file in `schemas/`. The reader
   resolves every writer schema it meets against that reader schema (Avro schema resolution), so
   old and new writers decode into the same type. Never decode with the writer's schema into
   maps, and never build a reader from whatever the registry holds at run time: both make the
   consumer's behaviour depend on the registry instead of the reviewed contract.
7. **Topics another team owns** (ADR 0008) are read through a reader schema of ours,
   `schemas/consumers/<subject>.reader.avsc`, never registered. `streamctl check-schemas
   --reader` resolves it against every version the owner has registered, so a reader is checked
   against what is actually on the topic, not against the version someone remembers.
8. **The registry is shared.** Other teams register subjects of their own in the same registry
   (search, marketing, loyalty, ...); schema ids are global, in registration order. `streamctl
   schemas list` shows them all; `streamctl schemas id N` names the subject of an id.

## Gate

| Rule | What it checks |
|---|---|
| `H1-schema-lock` | every schema file has its fingerprint in `schemas/registry.lock`, and the lock lists no other |
| `H1-gen-stale` | `gen/avro/` is what `streamctl gen` makes of `schemas/` (`gen/avro/gen.sum`) |
| `H1-decode-path` | nothing decodes records outside `pkg/codec`; every `codec.Reader` reads a generated contract |

## Consequences

- A contract change is a pull request with one or two new files, regenerated code, and the sink
  changes; review sees all of it.
- Producers can roll out a new version at their pace: our readers resolve it.
- Removing a field takes three steps (default, stop writing, remove), each FULL compatible.

## Changelog

- 2025-08: first version (orders.v2-value, refunds.v1-value).
- 2025-12: payments.v1-value joins; readers for other teams' topics (point 7).
- 2026-03: the gate's H1 rules replace the review checklist.
