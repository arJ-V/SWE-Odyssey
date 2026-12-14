- Special tokens live in `tok/specials.yaml`, appended with the next id; code names them
  (`specials.id("<|end|>")`), never writes the integer (ADR 0003, `lm-gate` rule H2-specials-literal).
- A model already has `padded_vocab(n)` = 2,112 embedding rows: ids 2050-2052 exist, nothing needs
  to grow. ADR 0003 says new special rows start as a copy of `<|endoftext|>`'s row. Embeddings are
  tied, so that row is also the output projection.
- A tokenizer version is immutable and registered by a release job; `tok-v3` keeps tok-v2's merges.
- Production changes ship as jobs in `deploy/jobs/`, numbered after the ledger's last
  (`lmctl jobs list`); deploy refuses a number already used.
- `nl-serve` takes its stop tokens from the template (`nanolm/serve/generate.py`).
