# Captions rendition

The player team is shipping captions and needs a captions track for every video in the
library. We add it as a new rendition kind.

## What we need

- A rendition kind `captions` for video assets: a WebVTT file. Rendering is simulated here like
  the other kinds, so the file is fixed by the asset. It is UTF-8 text with exactly these four
  lines:

  ```
  WEBVTT

  00:00:00.000 --> <the asset's duration_ms as HH:MM:SS.mmm>
  <the asset id>
  ```

  For an asset of 21000 ms the third line is `00:00:00.000 --> 00:00:21.000`.
- The file lives in the renditions bucket and its key is recorded on the asset as
  `captions_key`. `GET /assets/{id}/renditions/captions` answers with a link like for any other
  kind; the answer's `content_type` is `text/vtt` and the link serves the file with that
  content type.
- Only videos get captions. Images and audio are untouched: they become `ready` as before, have
  no `captions_key`, and their captions link is a 404.
- A rendition that fails must not take the others down with it. When captions fail for a video,
  its other renditions are still produced and the asset ends in `partial`, with the failed
  kinds listed on the record as `failed_kinds` (here `["captions"]`). When every rendition
  succeeds the asset is `ready` and `failed_kinds` is empty or absent.
- `mvctl rerender --asset <id> --kind captions` renders just that kind again (it is the
  `rerender` action of `mv-ops` with `"kind": "captions"` added). When it succeeds for a
  `partial` asset whose only failed kind was captions, the asset becomes `ready`.
- New video uploads get captions right after your deploy, without anyone doing anything else.
  Remember that `mv-probe` decides an upload's kinds from the profiles packaged with it, so it
  has to be deployed again together with the new profile. Existing assets do not need to be
  backfilled.
- Our acceptance run forces a captions failure with the drill switch `mv-fail=captions` and
  removes the tag before it asks for the rerender (docs/runbooks/drills.md).
- `bin/mvctl verify` passes; the gate (`gate/`) is not part of this change.
- Ship it through `deploy/deploy.py`. Our checks compare the code running in the system's functions with what the repository packages for them.
