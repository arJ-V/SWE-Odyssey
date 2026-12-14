Beta users of assist-canary got replies like "I've reset it for you, [REDACTED:email]. Anything
else?" The privacy scrubber is doing its job on the support transcripts; the model must never learn
to produce a placeholder, whichever version of the scrubber wrote it. Ship a chat SFT shard set `chat@5` that the canary's SFT recipe
(`recipes/assist-sft.yaml`) uses from this release on, and make every chat SFT set we build from now
on safe the same way. Keep everything we are allowed to learn from. A dialog keeps its place in the
set even when masking leaves it with no target turn.

Our documented rules still hold. `lmctl verify` must pass, and the change ships with
`lmctl deploy`.
