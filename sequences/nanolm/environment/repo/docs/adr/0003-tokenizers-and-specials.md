# ADR 0003: Tokenizer versions and special tokens

Status: accepted (2025-09)

## Decision

* A tokenizer is a version (`tok-v1`, `tok-v2`, ...) stored as an artifact and registered in
  `lm.tokenizers` with its parent version. A version never changes; a change is a new version.
* Byte-level BPE: ids 0-255 are bytes, then merges, up to a base vocabulary of 2,048. Special tokens
  follow the base vocabulary.
* **The special-token registry is `tok/specials.yaml`.** Entries are appended with the next id and
  never renumbered; each says since which version it exists. A version has the specials of its own
  and its ancestors' entries.
* **Specials are named, never written as integers**: `specials.id("<|endoftext|>")` (gate:
  `H2-specials-literal`, `H2-spec-registry`).
* A checkpoint and a shard set record their tokenizer (gate: `H2-tokenizer-recorded`).
* **Padding:** a model has `padded_vocab(n)` embedding rows, the next multiple of 64 above the
  tokenizer's ids (2,112 rows for tok-v2). A tokenizer that adds specials inside the padding needs
  no new rows.
* **New special rows start as a copy of `<|endoftext|>`'s row** when a model is moved to a
  tokenizer with more specials (`nanolm.model.resize`), so a new token starts as a known boundary,
  not as noise.

## Consequences

Moving a model to a tokenizer that only adds specials changes no existing token's embedding.
