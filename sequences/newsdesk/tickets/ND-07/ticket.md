# Retire the old mobile pages

The separate mobile pages under `/amp/` are being dropped: the regular pages are responsive now
and nobody maintains the old format. This ticket removes it everywhere.

## What we need

- **Stop producing them.** Publishing an article writes nothing under `amp/` any more, and an
  article page no longer carries the `<link rel="amphtml" ...>` line in its head. Apart from that
  line, article pages and section fronts are byte-for-byte what they are today.
- **Keep the old addresses alive.** Every mobile address that exists redirects to its article's
  current address: the object `amp/<...>/index.html` becomes a redirect stub like the ones at old
  article addresses (`WebsiteRedirectLocation` = `/<section>/<yyyy>/<mm>/<slug>/` of the article
  as it is addressed now). That includes the mobile addresses of articles that have moved since.
  Afterwards `amp/` contains nothing but redirect stubs, and they keep following their article if
  it moves again.
- **Remove the field.** `amp_enabled` is no longer an article field. `POST /articles` and
  `PUT /articles/{id}` with `amp_enabled` in the body answer 400
  `{"error": "unknown_field", "field": "amp_enabled"}`, and no stored article carries the
  attribute any more: not in the working copy, not in the live revision, not in a scheduled one.
- **Search.** Articles that had a mobile page were ranked higher. That boost is gone, for articles
  already in the index too: results are ordered by the documented score without it.
- **Manifest.** Every page rewritten, every object removed and every redirect written is listed in
  `cache-manifest.json`.
- A fresh environment (`deploy.py --all`) comes up in the same state: the archive still carries
  the flag, and its mobile addresses must end up as redirects there as well.

The archive's articles are live pages readers link to: leave their addresses as they are, and try
slug moves on articles you create.

`bin/deskctl verify` passes (neither `gate/` nor `bin/deskctl` changes); the change is in the repository
and deployed with `deploy/deploy.py`, and the code running in the four functions is what the
repository packages.
