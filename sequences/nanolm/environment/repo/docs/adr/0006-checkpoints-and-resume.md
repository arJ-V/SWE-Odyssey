# ADR 0006: Checkpoints and resume

Status: accepted (2025-10)

## Decision

* `ckpt/schema.yaml` lists every field a checkpoint holds and the order resume restores them in.
  `nanolm.train.checkpoint` writes every listed field (gate: `H4-schema-fields`); a change to the
  list is a new schema version.
* Checkpoints are artifacts named `<run>@<step>` and `<run>@final`, with a registry row (run, step,
  schema version, tokenizer, parent, whether it kept optimizer state). Recipes say how often to
  checkpoint (`checkpoint_every`) and how often to keep optimizer state (`optimizer_every`).
* **Resume** (`lmctl train resume <run>`) continues a run from its latest checkpoint with optimizer
  state, with the run's recorded recipe, and must train exactly as if the run had never stopped:
  the same documents in the same order and the same weights. `lmctl train check-resume` checks it
  for a recipe: N steps straight against M steps, save, resume, N-M steps.
* Loading uses `torch.load(weights_only=True)`.
