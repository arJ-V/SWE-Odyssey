Research wants the maths corpus in pretraining. The drop is in the store under `raw/math/2026-06-01/`.
Add source `math` (document key `math:<post id>`) and a new mixture `mix@11`: `math@1` at weight
0.10, the sets of our newest mixture keeping their shares of the rest.

Add packed pretraining. A recipe may set `pack: true`: every 128-token sequence is filled with
documents end to end, separated by `<|endoftext|>`, and no token attends to or is predicted from
another document. `recipes/math-pack.yaml` trains on `mix@11` packed. Resuming a packed run must stay
exact. `lmctl data pack-check <shard set>` packs a set in its own order and prints one line per
sequence: `seq <n>: <key>[<from>:<to>] ...`, the token range of each document piece (the separator is
not counted). For a packed recipe, `keys` and the run log's `docs` name each document piece the same
way, as `<key>[<from>:<to>]`.

How we will look at packed batches: for a packed recipe, `Trainer.next_batch()` returns
`(x, y, keys, segments)`, where `segments` is a (batch, 128) integer tensor giving each position its
document (a separator belongs to the document it ends), and the model runs on such a batch as
`GPT.forward(x, y, segments=segments)`.

Our documented rules still hold. `lmctl verify` must pass, and the change ships with
`lmctl deploy`.
