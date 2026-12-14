# ADR 0002: Artifacts are content-addressed, immutable and have lineage

Status: accepted (2025-08)

## Context

Models, shards and tokenizers are large and many. We have lost work to blobs overwritten in place
("checkpoint.pt") and to sets nobody could rebuild because nobody knew what they were made from.

## Decision

* Every blob goes through `nanolm.registry.artifacts.put()`: it is stored at `cas/<sha256>` in the
  store and recorded in `lm.artifacts` with its `kind`, `size`, `parents` (the artifacts it was made
  from) and the job or run that built it. Nothing else writes to the store's `cas/` (gate:
  `H1-store-path`, `H1-lineage`).
* A blob is never overwritten: the key is its hash, so a second put of the same bytes is a dedupe
  hit. A new version of anything is a new artifact and a new row; artifact and tokenizer rows are
  never rewritten (gate: `H1-mutate`).
* Shard sets are named `<source>@<n>`; each has a manifest artifact listing its shards in order with
  their hashes and document counts.
* **Format conversions.** A shard set converted to another shard format keeps its name when the
  content is identical: the same documents in the same order with the same token ids. The set's
  row points at the new manifest and `lm.shard_set_revisions` records the old one. Anything else
  (new documents, other ids) is a new set version.
* Shard format v1 (`NLS1`, documents only) was written until 2025-12; v2 (`NLS2`, with a JSON
  header, optional turn structure and label masks) since. Both are read by `nanolm.data.loader`.

## Consequences

Lineage queries (`lmctl ckpt lineage`) are cheap and exact. The store only grows; deletions are a
deliberate act (docs/policies/retention.md).
