# ADR 0012: Model cards and data reports

Status: accepted (2026-02)

## Decision

* `lmctl ckpt card <ckpt>` prints a model card: tokenizer, lineage, the sources its sets came from
  with their licence policies, the shard sets, its eval results and the takedowns honoured.
* `lmctl data report` prints documents per set and per source and what prep left out.
* Both are generated from the registry, never written by hand; a change to what a set or a source
  is must show in them.
