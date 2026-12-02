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
