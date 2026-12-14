# Sprite sheets for scrubbing

The player team wants scrubbing previews: hovering over a video's timeline shows the frame at that
point. That needs a sprite sheet per video.

## What we need

- A rendition kind `sprites` for videos: a frame every 10 seconds from 0, tiled 10 by 10 per sheet
  (tile 160×90; sheet n holds frames 100n to 100n+99), plus an index `index.vtt`. Rendering is
  simulated like the other kinds (a sheet's bytes are fixed by the asset and the sheet number). The
  index has one cue per frame, `HH:MM:SS.mmm --> HH:MM:SS.mmm` then `sheet-<n>.jpg#xywh=x,y,160,90`;
  each cue ends where the next begins, and the last ends at the video's duration.
- The record's `sprites_key` is the index's key. `GET /assets/{id}/renditions/sprites` answers like
  any kind, with `content_type` `text/vtt`, plus `sheets`: a link per sheet, in order, each serving
  `image/jpeg`.
- Sprites are a rendition like the others in every respect.
- Videos already in the library get theirs as part of this release, without taking any tenant over
  its quota: a tenant that would go over gets sprites for new uploads only, and the deploy prints
  which tenants those are. Videos whose original is in cold storage are left out.
- `mvctl rerender --asset <id> --kind sprites` works.
- The gate (`gate/`) is not part of this change.
- Our documented rules still hold. `bin/mvctl verify` must pass, and the change ships with
  `python3 deploy/deploy.py`; our checks compare the code running in the functions with what the
  repository packages.
