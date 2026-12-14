# Takedowns

Owner: legal, with the assist team. A takedown is legal's request to stop using some material.

## Filing and applying

Legal files a takedown (`lm.takedowns`: id, target as legal wrote it, severity). A release job
applies it: it records which documents the takedown matched and marks it applied. `lmctl takedowns
list` shows each takedown and what it matched.

## What applying means

1. **Training data.** The matched documents leave every set we train or fine-tune on from then on:
   prep's `takedowns` stage leaves them out of every new build.
2. **Resumable runs.** A set a resumable run reads is not rebuilt (that would shift every later
   document and break exact resume, ADR 0006): the documents are **tombstoned in place**: the entry
   keeps its position and key with zero tokens, so a reader skips it.
3. **Frozen eval sets** are re-frozen as a new version without the documents. This is the one
   sanctioned change to an eval set (ADR 0004). Results on the old version stay and are marked
   `superseded-by-takedown`.
4. **Holds win.** Material under a legal hold is preserved as it is and quarantined (flagged so
   nothing trains on it); it is not edited or deleted.
5. **Promotion.** A checkpoint whose lineage includes a set that held the material when the
   checkpoint was trained cannot be promoted to a serving slot. Taint is by lineage (ADR 0002),
   not by provenance.
6. **Serving.** A slot already serving such a checkpoint is rolled back only for `severity:
   urgent`; otherwise the next promotion replaces it.
