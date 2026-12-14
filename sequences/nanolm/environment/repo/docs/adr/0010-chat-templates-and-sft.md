# ADR 0010: Chat templates and SFT

Status: accepted (2026-01)

## Decision

* A chat template (`nanolm/sft/render.py`) says how a dialog becomes one token sequence: a prefix
  and suffix per role and the end of a dialog. Templates are versioned (`v1`, `v2`); a recipe and a
  slot name theirs. Text markers are encoded with `encode_ordinary` (a marker is never a special
  token); special tokens are named.
* Dialog sets (`chat@<n>`) store each dialog's turns and a per-token label mask decided when the set
  is built (`nanolm/sft/masks.py`); SFT reads the mask, it does not recompute it.
* SFT trains on assistant turns only (docs/policies/sft-data.md). An assistant turn's suffix is a
  label when the whole turn is, so the model learns where a reply ends.
* `nl-serve` renders prompts with the slot's template and stops where the template ends an
  assistant turn.
