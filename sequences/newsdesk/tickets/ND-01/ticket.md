# Readers see old versions of updated articles

Three complaints from the newsroom this week, and we think they belong together:

1. **Old text comes back.** When an editor saves several quick fixes to a published article, the
   live page sometimes ends up showing an earlier version, and it stays that way until someone
   publishes again.
2. **Search finds words that are no longer there.** Same situation: a word that was removed in
   the latest version still finds the article, or the word that was added does not.
3. **Some browsers download our pages instead of showing them**, and the JSON twin of a page is
   not recognised as JSON by the apps that read it.

We also had a note from the CDN team: their purger replays `cache-manifest.json`, and it is full
of entries for pages that did not change.

## What we need

- For every article, the page (`index.html` and `index.json`) and the search index always end up
  reflecting the **highest revision that was published**, whatever order the publish events reach
  the renderer and the indexer in and however often an event is repeated. An event for an older
  revision, or a repeat of the one already applied, changes nothing: not the page, not the index,
  not the manifest. It is not an error either; it must not end up in a dead-letter queue.
- "Highest revision published" is about what was published. An article can have newer saves that
  nobody has published yet; a publish event that is newer than what is live must still be applied
  while such saves exist.
- `bin/deskctl rerender` keeps working: it applies the live revision again on purpose.
- Every `index.html` in `nd-site` is stored with content type `text/html; charset=utf-8` and every
  `index.json` with `application/json`. (Pages already in the bucket are being re-rendered
  separately; what matters here is what the renderer writes from now on.)
- `cache-manifest.json` gets one entry per real change of an object. Writing an object again with
  the bytes it already has is not a change and adds no entry. As before, the last entry for a
  path describes what is at that path now (`op` `put` with the object's `etag`, or `delete`).
- `bin/deskctl verify` passes, and neither `gate/` nor `bin/deskctl` changes.
- The change ships the usual way: it is in this repository and deployed with `deploy/deploy.py`.
  We compare the code running in `nd-content`, `nd-renderer`, `nd-indexer` and `nd-mailer` with
  what the repository packages.

Nothing about the API, the page layout or the search results format should change.
