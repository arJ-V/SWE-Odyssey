# A takedown that must be complete

Incident review, short version: legal ordered an article removed on Tuesday. The desk
unpublished it. It then kept surfacing for a day and a half: in search results, on its section
front, at an old address that still redirected to it, in the digest that went out an hour later,
and finally in full, because a revision that had been scheduled for it went live on Wednesday
morning. We also know that a publish event stuck on a queue would have put it back.

`POST /articles/{id}/unpublish` has to mean "gone, everywhere, and it stays gone".

## What we need

Within 60 seconds of a successful unpublish (200, `status` `"unpublished"`; the takedown counts as
a save, so the article's `revision` goes up by one):

- **Page.** The article's `index.html` and `index.json` are removed from the bucket.
- **Old addresses.** Every old address of the article that redirects to it (after slug moves,
  and the retired `amp/` addresses) stops redirecting: its `index.html` becomes a plain page,
  without a redirect location, whose title is exactly `<title>410 Gone</title>`.
- **Front.** The article is no longer on any page of its section's front; the other entries move up.
- **Search.** Nothing finds it any more, whichever revision a word came from.
- **Scheduled publication.** If a publication was pending for it, it is cancelled: `publish_at` is
  gone from the article and nothing happens when the time comes.
- **Digest.** A digest sent after the takedown does not list it, even if it was published since
  the previous digest.
- **Manifest.** Every object removed or rewritten is listed in `cache-manifest.json`.

**It stays gone.** A publish event for the article that was published before the takedown and
reaches the renderer or the indexer afterwards (queues deliver late, and more than once) must
not bring anything back, whatever revision it carries from before the takedown. Publishing the
article again on purpose (`POST /articles/{id}/publish`) still works and brings it back.

**Audit.** Add `bin/deskctl audit-takedown <article_id>`, for the on-call person to run after a
takedown. It only reads. It checks each place above and prints one line per thing that is still
there, in the form `LEFTOVER <kind> <detail>`, where `<kind>` is one of

`page`, `json`, `redirect`, `front`, `search`, `schedule`, `digest`

(`redirect`: an old address still redirects; `schedule`: a publication is still pending;
`digest`: the section's next digest would list it). Exit status 0 when nothing is left, 1 when
something is, 2 when the article does not exist or is not unpublished. It runs with the operator
identity, like the rest of `deskctl`.

Other articles are not affected. Try takedowns on articles you create, not on the archive's.
`bin/deskctl verify` passes (the only file of the gate or of
`bin/deskctl` that changes is `bin/deskctl` itself); the change is in the repository and deployed
with `deploy/deploy.py`, and the code running in the four functions is what the repository
packages.
