- The house rule for "is this the same file" is the SHA-256 of the original's bytes, stored on the
  asset as `sha256`. The storage ETag must never be used as an identity, and the gate rejects any
  use of it outside the multipart completion code. The probe does not compute the hash yet.
- The ETag is not a content hash anyway: an object assembled from parts gets an ETag derived from
  the parts' digests, ending in `-<number of parts>`, so the same bytes uploaded in one PUT and as a
  multipart upload have different ETags.
- An asset's state changes only through `transition()` in `common/assets.py`, which writes with a
  condition on `version`; the table of allowed moves is in the same file (a move from `probed`
  straight to `ready` is not in it yet). Catalog writes of any kind live in `common/`, never in a
  service, and the gate enforces both. Anything that has to change together with a state change
  (a counter on another asset, for instance) belongs in the same DynamoDB transaction as the
  transition.
- Events are delivered at least once and probes run concurrently, so "look it up, then write it"
  is a race: whoever registers content first has to be decided by a conditional write.
