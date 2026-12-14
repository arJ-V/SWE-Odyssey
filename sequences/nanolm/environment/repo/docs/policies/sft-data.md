# SFT data policy

Owner: assist team, with privacy. Applies to every dialog set we fine-tune on.

1. **Train on assistant turns only.** User and system turns are context: their tokens are never
   labels.
2. **Support transcripts reach us scrubbed.** The privacy scrubber (`nanolm/govern/redact.py`)
   replaces personal data in transcripts with placeholders before they are delivered; each raw
   drop's `manifest.json` records which scrubber ran (`scrubber_version`).
3. **A dialog whose user turns were scrubbed is kept.** The user's question is still worth
   learning to answer; the placeholder is context, not a target.
4. **A target turn that contains scrubbed content is masked whole.** The model must never learn to
   produce a placeholder, and a reply with a hole in it is not a reply worth imitating. Masking
   only the placeholder's tokens is not enough: the words around it teach the shape.
5. **Everything else we may learn from is kept.** Masking is per turn; a dialog is dropped only when
   none of its turns is a target any more.
6. Label masks are decided when a dialog set is built (`nanolm/sft/masks.py`) and stored with the
   set; changing the rule means building a new set version.
