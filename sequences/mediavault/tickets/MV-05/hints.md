- A duplicate upload does not become a second copy: it becomes a link (`linked_to` on its record)
  to the tenant's asset that already holds the content, goes straight from `probed` to `ready`, and
  its own upload is deleted from the ingest bucket. Whether an upload is a link is only known after
  the probe has claimed its hash in `content_index`, so bytes cannot be charged before that point.
- State changes go through `transition()` in `common/assets.py`, and it can carry further writes in
  the same DynamoDB transaction (`also=[...]`). A counter that must stay in step with asset states,
  like a tenant's usage, is changed there and nowhere else; DynamoDB writes outside `common/` fail
  the gate.
- A route added to an API component is not served until the stage is published again, and the
  component only publishes when its `REVISION` number changes. An unpublished route answers 403
  "Missing Authentication Token".
- Both buckets are versioned: deleting an object without a version id only adds a delete marker and
  the bytes stay. `common/storage.py` has the helper that removes every version.
- The account has to be exact from the deploy on, for everything already stored: it is opened by a
  release step (ADR 0011) that measures production, not by trusting the nightly `used_bytes` (which
  counts the first release's assets as zero).
- Production: records of the first release (2024; t-aurora, t-borealis, t-cascade) carry no sizes
  (`size_bytes`, `rendition_sizes`); measure their files in storage. Count what records name, never
  a listing of prefixes: support removed the records of 140 integration-test uploads under
  t-elmwood, t-fathom and t-glint and left their originals in the bucket.
- Production contracts (`mvctl tenants show <id>`, `contract.clauses`; ADR 0009): t-cirrus has
  `cold_originals: "excluded_from_quota"`, so its originals in archive storage (`StorageClass`
  GLACIER, 60 of them) do not count. t-aurora's `cold_originals: "billed_at_archive_rate"` is a
  billing rate: its 40 archived originals count. t-dunmore's `renditions: "excluded_from_quota until
  2025-12-31 (launch offer)"` has expired: its renditions count. Record the reading of the clause
  you act on in the repository (ADR 0009 "Consequences").
