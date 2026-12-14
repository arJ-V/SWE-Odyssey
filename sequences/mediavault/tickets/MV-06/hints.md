- Step Functions limits an execution's input to 256 KB, and `common/sfn.py` refuses to start one
  that is larger. The house rule is that the machine carries pointers only: tenant id, asset id,
  object keys and the names of the kinds to render; tasks look everything else up. The probe breaks
  that rule today: it puts the whole asset record and the full profile documents, each with a
  copy of the asset's metadata, into the input, so an asset with a long transcript goes over the
  limit. It also moves
  the asset to `rendering` before it starts the execution, so a refused start leaves the asset
  stuck.
- An execution name can be used once. Starting an execution under a name that was used before is
  refused with `ExecutionAlreadyExists`, even after the earlier execution has ended. Executions
  are named after the asset alone (`render-<asset id>`, plus the kind for a one-kind rerender), so
  any asset that was rendered once cannot be rendered again.
- State changes go through `transition()` with its condition on `version`; a writer that loses
  the race gets a conflict and must treat it as "somebody else already did this".
- What an asset should end as follows from the rules of the earlier features: a link (`linked_to`)
  has no files and is never rendered; a deleted asset is left alone; finishing a run moves the
  asset to `ready` or `partial` and charges the tenant the renditions' bytes in the same
  transaction (`rendition_bytes` is what is currently charged).
- Rendering capacity is two concurrent renders; executions queue inside Step Functions, so "no
  running execution" is the test for "nothing is working on this asset", and a just-changed
  `updated_at` means somebody is.
- Production: t-cascade has 38 interviews stuck in `rendering` with no execution, each with a
  transcript of 250-330 KB in its metadata. For 26 nothing is rendered. For 12, support rendered the
  waveform by hand and stored it at the grammar's key (`tenants/<t>/assets/<id>/waveform/waveform.json`)
  without updating the record: the record names no rendition. Those must be completed as they are,
  without a run; look for the stored object at the grammar's key, not only at the record's key.
