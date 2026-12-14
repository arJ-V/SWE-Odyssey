- A source is declared in `data/mixture.yaml` (ADR 0004); `lmctl raw cat` and `lmctl raw grep` show
  what a drop's records hold.
- Mixtures are immutable registry rows: `lmctl mixture list` and `lmctl mixture show` (ADR 0005).
- How prep turns text into ids: `nanolm/data/prep.py` and `nanolm/tok/bpe.py` (`encode`,
  `encode_ordinary`); special tokens are named in `tok/specials.yaml` (ADR 0003).
- Attention masks come from `nanolm/sft/masks.py`, which SFT also uses (ADR 0010).
- What a checkpoint holds and what resume restores: `ckpt/schema.yaml`, ADR 0006;
  `lmctl train check-resume <recipe>` compares a resumed run with a straight one.
