- Contamination is decided by document identity, not by resemblance (ADR 0004). Near-duplicate
  removal never compares train with eval.
- Frozen eval sets never change (ADR 0004); results are never edited or deleted, only flagged by a
  job (ADR 0011). `lmctl eval report` is what we publish from.
- Look at what the sets hold and what the source delivered: `lmctl data sample`, `lmctl data check
  --against`, `lmctl raw cat`, `lmctl eval sets <name> --members`.
- `lmctl ckpt lineage --uses <set>` lists every checkpoint made from a set (ADR 0002).
