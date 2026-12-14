# ADR 0004: The data catalog, splits, frozen eval sets and contamination

Status: accepted (2025-09)

## Decision

**Catalog.** Every source is declared in `data/mixture.yaml` with: adapter, kind, key rule,
licence policy, dedupe policy, split and shard format (gate: `H3-source-decl`). The key rule gives
each document its identity, `<source>:<id>`.

**Prep stages**, in this order (gate: `H3-stage-order`):

1. `adapt`: raw records to documents (the source's adapter).
2. `normalise`: line endings, trailing spaces, blank runs.
3. `licence`: drop what the source's licence policy does not allow.
4. `dedupe_exact`: drop documents whose normalised text repeats one already kept.
5. `split`: `blake2b(salt, key) mod 1000 < eval_permille` goes to eval; train sets never hold
   eval-split documents.
6. `dedupe_near`: MinHash near-duplicate removal (Jaccard threshold, character shingles), **inside
   the source's train split only**. A train document is never removed for resembling an eval
   document: near-duplicates of eval documents are a measurement question, not a data one.
7. `exclude_eval`: documents that are members of a frozen eval set of the same domain.
8. `takedowns`: documents an applied takedown names (docs/policies/takedowns.md).
9. `tokenize`.

**Frozen eval sets.** An eval set is drawn once, by the split rule, through the same stages, and
frozen by name and version, `ev-<domain>@<n>` (`nanolm.eval.evalsets.freeze`). Its members never
change and its row is never updated (gate: `H3-evalset-frozen`). A new draw is a new version; old
results keep pointing at the version they used.

**Contamination is decided by document identity**: a train set must not hold a frozen eval
member's document. Content similarity is not identity (see stage 6).

## Consequences

Results on one eval version stay comparable forever. A source whose ids change needs care: the
identity of a document is its key.
