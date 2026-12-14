We want the assistant to know our own code. The snapshot of our repositories is in the store under
`raw/code/2026-05-30/`. Add source `code`: document key `code:<repo>/<path>`, only repositories we
may train on, exact duplicates and near-duplicates removed the way our other sources do it, and a
frozen eval set `ev-code@1` drawn by our usual split. Pretraining gets it at weight 0.15 in a new
mixture `mix@9`, the other sources keeping their shares of the rest, and `lmctl eval suite`
reports a `code` domain.

Our documented rules still hold. `lmctl verify` must pass, and the change ships with
`lmctl deploy`.
