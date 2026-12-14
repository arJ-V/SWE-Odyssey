# Retire small thumbnails and the first release's bucket

No client has asked for a `thumb_small` rendition since the grid moved to previews, and
`mv-legacy-thumbs` is the last piece of the first release's storage. Both go.

## What we need

- No new asset gets the rendition. The delivery API answers `410` for kind `thumb_small`, for every
  asset; other kinds are served exactly as before.
- No catalog record carries it any more, in any form, and it counts toward no asset's rendition
  bytes.
- `mv-legacy-thumbs` is gone, with everything in it and every old version, and so is the queue it
  notified, `legacy-thumbs-events`. Nothing grants access to either.
- Everything else that works today keeps working.
- All of this happens through the deploy. `deploy.py --all` on a new environment never creates the
  bucket, the queue or the rendition, and deploying again changes nothing.
- The gate (`gate/`) and `bin/mvctl` are not part of this change.
- Our documented rules still hold. `bin/mvctl verify` must pass, and the change ships with
  `python3 deploy/deploy.py`; our checks compare the code running in the functions with what the
  repository packages.
