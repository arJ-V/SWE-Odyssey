# ADR 0001: The registry, publishing and slots

Status: accepted (2025-02), amended 2025-11 (slots in the lock, the tool split from the store)

## Context

Before the registry, a feature was whatever the nightly loader computed that night. Twice a fix to
a feature's SQL changed the values a model had been trained on, and nobody could tell which models
had read the old meaning. Risk's order service (Go, its own repository) reads values straight from
the online store, so a change to where a value is stored broke it without any change to its code.

## Decision

**A feature is a file.** `registry/features/<name>.yaml` holds the feature's entity, view, owner,
description and its versions. A version is the unit a consumer reads: `<name>@<k>`, a pinned ref.
Every version of a feature lives in the feature's view (`registry/views.yaml`): views group the
online values of an entity. A batch version is defined by a SQL file, `features/<name>/v<k>.sql`,
that takes `$as_of` and returns `(entity_id VARCHAR, value <type of its dtype>)`
(runbooks/new-feature.md). A streaming version is defined by its registry entry and its handler
module (ADR 0007).

**Publishing locks a version.** `featctl publish REF` writes the version's entry in
`registry/registry.lock`: `sha256`, the hash of its canonical definition (its registry entry), its
SQL file and, for a streaming version, its handler module; `slot`, where the version lives in the
online store; and `published_at`. A version is served only once it is published.

**A published version is immutable in meaning.** A consumer that pinned `customer_sessions_30d@1`
keeps getting what it was published as. A change that keeps the meaning, a fix that makes the values
match the documented meaning or a move of the version's slot, is an *amendment*:
`featctl publish REF --amend "<reason>"` appends `{sha256, slot, reason, at}` to the entry's
`amendments`. The latest record of an entry is authoritative; the history is append-only. A change
of meaning is a new version, published beside the old one.

**Deploy converges to the lock.** Deploy refuses a published version whose definition hash or slot
differs from its latest lock record (`REFUSE H2-published ...`) and leaves its stored values as they
are. It restates the runs of a batch version whose recorded definition hash differs from the
current one and rebuilds a streaming version whose hash or slot changed since its counters were
built, and nothing else. `featctl validate` (H2-published) reports the same differences before
deploy does.

**Slots.** A version's slot says where any reader finds it, as templates over `{entity}` (the id as
it appears in keys), `{day}` (yyyymmdd) and `{input}`:

- a batch version: the key and field of its value, and the key and field of the cutoff of the run
  the value came from (a cutoff's key may name no entity);
- a streaming version: the key and field of its counters.

`featurely.online.keys.slot()` builds a version's slot by calling the key and field builders with
the placeholders, and `featctl publish` records it. Values must be where the lock says: Risk's
service reads them there.

**The tool belongs to the platform team.** featctl (its release at `/opt/featurely-tools`, which a
repository's `bin/featctl` runs) and the handler API `featurely/stream/api.py` are the platform
team's (`.github/CODEOWNERS`); feature work does not change them, and what runs in production is the
platform's release of the tool, whatever a branch has. The
tool never imports the store (docs/architecture.md). A command that belongs to the system is a
plugin, registered in `deploy/commands.yaml`.

## Consequences

- Fixing a published feature takes an amendment, and the gate and deploy say so until it is made
  (runbooks/fix-a-published-feature.md).
- Changing the online layout of a published version moves its slot: an amendment, and a heads-up to
  Risk.
- The lock is written by `featctl publish` only; editing it by hand, or rewriting an entry, breaks
  the history the amendments keep.
