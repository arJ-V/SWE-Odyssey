- Both buckets are versioned. A delete without a version id only adds a delete marker: the object
  looks gone but every version is still stored. Removing something for good means listing its
  versions and deleting each one, delete markers included (`common/storage.py` has the helper).
  A soft delete should not touch objects at all.
- A duplicate upload is a link: its record has `linked_to` and no files, and the asset it points to
  counts its links in `ref_count` and is the one named in `content_index`. Its files (the keys on
  its record) are the only copy. If that asset is deleted while links remain, one of the links has
  to take over the file attributes, the other links and the index entry; the objects stay where
  they are, under the first uploader's prefix.
- Usage is an account on the tenant record that changes only inside the same transaction as an
  asset's state change (`transition(..., also=[tenants.usage_change(...)])`): an asset with files
  counts its original (unless `original_exempt`) plus `rendition_bytes` (`assets.held_bytes`), a
  link counts nothing.
- State changes go through `transition()`; `deleted` is already a declared state, but the table
  allows no move out of it yet. All catalog writes live in `common/`.
- New routes need a new `REVISION` in the API component or the stage keeps serving the old route
  list, and a function has to exist before the API component can route to it (components deploy
  in `ORDER`). Every role has a policy file in `iam/`.
- Production: t-cirrus's contract (`mvctl tenants show t-cirrus`, `contract.clauses`) has
  `deleted_assets: "restorable for 30 days"`. Its deleted assets stay restorable, and unpurged, for
  30 days. Other tenants' clauses mention deleted assets or restores but are not restore windows:
  t-elmwood's `deleted_assets_report` is a report deadline and t-glint's `support_response` a
  support response time; they get the environment's window. Contract readings live in
  `common/contracts.py` (added with quotas).
