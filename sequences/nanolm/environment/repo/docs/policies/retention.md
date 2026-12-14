# Retention

Owner: ML platform. The store is shared and finite (`lmctl store usage`). This policy says what we
must keep and how anything is deleted.

## What must be kept

* **Legal holds.** Anything under a legal hold is kept whole, with everything it was made from,
  until legal releases the hold. Holds are recorded as checkpoint or run tags `hold:<case>`
  (since 2026-01).
* **Serving.** Every serving slot's checkpoint, with its lineage.
* **Active mixtures.** The shard sets of every mixture a recipe in `recipes/` names, and of the
  mixture of every resumable run.
* **Frozen eval sets.** Every version, forever (ADR 0004).
* **Resumable runs** (status `paused` or `running`): the checkpoints they can resume from and what
  those were made from.
* **Current results.** The final checkpoint of every run that is not superseded.
* Tokenizers and run logs (small, and needed to read everything else).

"With its lineage" means the checkpoints it came from, the shard sets its runs read (their
manifests and shards) and its tokenizer.

## What may go

Anything no rule above keeps. In particular:

* intermediate checkpoints of finished runs;
* a run that is superseded and whose evals are recorded is not kept for its own sake (its notes
  may say what it was waiting for; the rows say whether that happened);
* shard sets nothing kept reads;
* scratch artifacts from experiments.

## How

Deletion is a release job (ADR 0009) that removes the blobs and records each deletion in
`lm.store_deletions`; never by hand. `lmctl store gc --dry-run` lists candidates.
