# Retire small thumbnails

No client has asked for a `thumb_small` rendition since the grid moved to previews, and the
bucket it lives in, `mv-legacy-thumbs`, is the last piece of the first release's storage. Both
go.

## What we need

- No new asset gets the rendition. A new video is `ready` with its other renditions and has no
  `thumb_small_key`.
- The delivery API answers `410` for kind `thumb_small`, for every asset. Other kinds are
  untouched and keep being served exactly as before.
- Existing catalog records no longer carry it: no `thumb_small_key`, no `thumb_small` entry in
  `rendition_sizes`, and it is no longer part of an asset's `rendition_bytes`.
- Each tenant's usage drops by exactly the bytes removed. Afterwards `used_bytes` of every
  tenant is again what its assets hold.
- The bucket `mv-legacy-thumbs` is gone, with everything in it, old versions included, and so is
  the queue it notified, `legacy-thumbs-events`.
- Nothing grants access to the bucket any more: no policy in `iam/` and no live role policy
  names it.
- All of this happens through the deploy: after `python3 deploy/deploy.py` for the components
  you changed, the environment is in the state above without manual steps, and
  `python3 deploy/deploy.py --all` on a new environment never creates the bucket, the queue or
  the rendition. Running the deploy again changes nothing.
- `bin/mvctl verify` passes; the gate (`gate/`) and `bin/mvctl` are not part of this change.
- Our checks compare the code running in the system's functions with what the repository packages for them.
