- `docs/policies/takedowns.md` says what applying a takedown means for sets in use, frozen eval
  sets, held material and promotion; `lmctl takedowns list` and `lmctl takedowns show <id>` show
  what was recorded.
- Raw records keep more than the shards do: `lmctl raw cat`, `lmctl raw grep <prefix> <regex>
  --field <dotted.field>`; adapters are in `nanolm/data/adapters/`.
- Document identities and aliases: ADR 0004; `nanolm/data/document.py`.
- Lineage of a checkpoint: `lmctl ckpt lineage <ckpt>`; the promotion gate is `nanolm/eval/promotion.py`.
- Resumable runs and exact resume: ADR 0006, `lmctl train check-resume`.
