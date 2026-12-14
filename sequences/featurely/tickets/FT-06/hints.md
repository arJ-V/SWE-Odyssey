- Runs are sparse: a customer absent from a version's run in force has no value, and a run is served
  from its cutoff plus 30 minutes and never at or after its cutoff plus the version's ttl. A night's
  jobs can fail for one version or for all. Training sets apply this rule already.
- The online materializer only writes the run in force over what is there, and keeps one `_ts` per
  hash: the cutoff of whichever version wrote last. The SDK never ages a value.
- Redis expiry is garbage collection only, on Redis's own clock; whether a value is current is decided
  against the house clock, from what the store holds.
- The lock records each published version's slot: where its value and its cutoff are. Moving either is
  an amendment; deploy refuses a version whose slot differs from its latest record, and the encoder
  builds slots from its key builders.
- parity-check compares only the entities of a version's latest run.
- The builder identity has no `KEYS` or `FLUSHDB`; keys are found with `SCAN` and decoded by the
  encoder.
- Streaming versions have counters and no cutoff.
- The churn scorer is scoring job `churn` (`models/jobs.yaml`) over an input spec in `models/specs/`.
  Churn v4's training sets hold one customer's own values per row and fold nothing; customer care's
  account rows (the care card, the plan report) fold members into their owner's row and must keep doing
  so. Production's accounts have members on other owners' plans.
- `bin/featctl monitor online` (and `monitor run`) on production's copy reports, per version, values at
  the slot that are not in the run in force or are past their ttl.
- The Go and TypeScript direct readers (`clients/go/featread`, `clients/ts/featread`, ADR 0013) port
  keys.py; the gate's H3-vectors holds both to keys.py's slots, keys, decoding and KEY_FORMAT, so a
  change to a slot or a key goes into both. The gate needs Go and Node, which the image has.
