# 3. Output paths and the cache manifest

Status: accepted

## Context

The site is static files in `nd-site` behind a CDN. The CDN caches aggressively; it only fetches
a path again when it is told the path changed. Paths were once built by string formatting in
four places, and they did not agree about zero-padded months.

## Decision

- An article renders to `<section>/<yyyy>/<mm>/<slug>/index.html` and `index.json`, with the year
  and month of its first publication. Every key in `nd-site` is built by `common/paths.py`.
- Objects in `nd-site` are written and deleted only through `common/site.py`. Each change is
  appended to `cache-manifest.json` (`common/manifest.py`): `{"path", "op": "put", "etag", "at"}`
  for a write, `{"path", "op": "delete", "at"}` for a removal. The CDN purger replays the manifest
  in order, so for every path the last entry must describe what is at that path now.
- The manifest lists changes. Writing a page again with the same bytes is not a change, and a
  purge for it throws away a perfectly good cache entry.
- Pages are served straight from the bucket, so an object's metadata is what the reader's browser
  gets: HTML is `text/html; charset=utf-8`, JSON is `application/json`.

## Consequences

`deskctl verify` rejects code that calls the S3 write operations outside `common/site.py` or
spells out site key names outside `common/paths.py`.
