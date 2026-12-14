- ADR 0006 and `ckpt/schema.yaml`: what a checkpoint holds and what resume restores, in order.
- A run reads its mixture from the registry and reloads it every `reload_mixture_every` steps
  (`nanolm/train/trainer.py`). ADR 0005 says mixtures never change; the registry keeps an audit
  trail of any change (`lmctl mixture history`).
- What a run did is recorded: `lmctl runs show`, `lmctl runs log`, `lmctl runs steps` (provenance,
  ADR 0007).
- `lmctl train resume <run> --dry-run` shows what a resume would read next.
- Schema changes are migrations; registry rows and checkpoints ship as jobs (ADR 0009).
