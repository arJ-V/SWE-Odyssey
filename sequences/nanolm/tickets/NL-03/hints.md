- The SFT data policy is `docs/policies/sft-data.md`: what is kept, what is masked, and how much.
- Label masks are decided when a dialog set is built (`nanolm/sft/masks.py`, called from prep's
  tokenize stage) and stored with the set.
- Transcripts reach us already scrubbed; each raw drop's manifest says which scrubber ran
  (`lmctl raw manifest chat/<date>`). Look at what the canary was trained on: `lmctl runs show`,
  `lmctl data sample <set> --role assistant`, `lmctl data grep`.
- A shard set is registered by a job (op `build_set`); prep's later stages (eval exclusion,
  takedowns) apply to every build.
