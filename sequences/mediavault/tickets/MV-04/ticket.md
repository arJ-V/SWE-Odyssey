# Dedupe identical content within a tenant

Tenants upload the same file over and over: the same clip attached to five projects, a re-sent
mail attachment. Today every copy is stored and rendered again. Stop doing that.

## What we need

- When the bytes of an upload are identical to those of an asset the same tenant already has,
  the new asset is not rendered. It becomes `ready` at once (within 15 seconds of the upload)
  and its record carries `linked_to`: the id of the asset that already holds that content. The
  existing asset is unchanged and is never itself a link.
- The new asset remains an asset of its own: its own id, its own `original_name`, its own
  metadata, listed like any other.
- A link stores nothing of its own. No rendition objects are written for it, the rendition
  machine is not started for it, and the copy it uploaded is removed from the ingest bucket,
  every stored version of it. We do not keep the same bytes twice.
- A link's files are the files of the asset it points to: for every rendition kind that asset
  has, the delivery API answers for the link as it does for that asset, and the link it returns
  serves the same bytes.
- Matching is by content and does not depend on how the bytes arrived: a file uploaded in one
  PUT and the same file uploaded through the multipart routes match.
- Nothing is shared across tenants. The same file uploaded by two tenants is stored and
  rendered for each.
- When identical files of one tenant arrive at the same moment, exactly one of them ends up
  holding the content and the others link to it. Our acceptance run creates that situation
  with the drill switch `mv-probe-hold` (docs/runbooks/drills.md) and hands the storage events
  to `mv-probe` at the same time.
- Only uploads from now on need to be matched with each other; the existing library does not
  have to be indexed.
- The gate (`gate/`) and `bin/mvctl` are not part of this change.
- Our documented rules still hold. `bin/mvctl verify` must pass, and the change ships with
  `python3 deploy/deploy.py`; our checks compare the code running in the functions with what the
  repository packages.
