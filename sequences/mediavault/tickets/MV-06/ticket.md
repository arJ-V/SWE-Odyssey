# Download links fail for some assets

Partners report that a share of the download links we hand out do not work, and the reports
fall into three groups:

- **403 on every link to an original.** Originals live in the encrypted ingest bucket; no
  partner has ever downloaded one through the delivery API. Links to small thumbnails
  (`thumb_small`) answer 403 as well.
- **Wrong content type.** Previews and waveforms arrive with a content type the players reject:
  it is not the one the rendition's profile declares. Captions happen to be right.
- **Links that point nowhere.** For assets that share content with another upload, and for some
  assets that were deleted and restored, the link to the original names a key that does not
  exist.

## What we need

Every link the delivery API returns works, for every asset that is `ready` or `partial` and
every kind it has (`original` included):

- A plain GET of the link from an ordinary HTTP client, sending no special headers, answers 200
  with the bytes of the stored file. This holds for library assets that were rendered long ago
  as much as for new uploads.
- The content type the link serves, and the `content_type` in the API's answer, is the one the
  rendition's profile declares. For `original` it is the asset's own `content_type`.
- Links resolve to the right object for links to shared content, for an asset that took over
  shared files when their first uploader was deleted, and for assets that were deleted and
  restored, whichever of those they were.
- A link is valid for five minutes and no longer: `expires_in` is 300, and the link's own
  expiry parameter says the same. (Storage in this environment does not enforce expiry, so our
  check reads the link's parameters.)
- The delivery role (`mv-deliver-role`, policy in `iam/`, applied by the deploy) is allowed to
  read whatever the function signs links for. The live policy is the repository's file.
- Unknown kinds, kinds an asset does not have, deleted assets and other tenants' assets keep
  answering 404.
- `bin/mvctl verify` passes; the gate (`gate/`) and `bin/mvctl` are not part of this change.
- Ship it through `deploy/deploy.py`. Our checks compare the code running in the system's functions with what the repository packages for them.
