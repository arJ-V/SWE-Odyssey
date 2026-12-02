# Duplicate slugs and broken links

Two long-standing complaints about article addresses, and the archive is full of the damage:

- **Two articles on one address.** When two articles of a section get the same headline at about
  the same time (wire copy, mostly), both can end up with the same slug. They render to the same
  directory and one overwrites the other.
- **Editing a headline moves the article.** The slug follows the headline on every save, so a
  published article whose headline is fixed gets a new address. Every link to the old one, ours
  and everybody else's, keeps pointing at a copy that is never updated again.

## What we need

**Unique and stable.** A slug is unique within its section, and it is fixed when the article is
first published.

- The first publication takes the slug of the headline; if another article of the section owns
  that slug, it takes the slug with the next free numeric suffix (`-2`, `-3`, ...). This must hold
  when articles are published at the same moment: however many go out together, each ends up
  alone at its own address, serving its own page.
- Saving or publishing a published article again never changes its slug, whatever happens to the
  headline. (A draft that was never published may keep following its headline.)
- An address that was ever live belongs to its article for good: no other article can get it,
  not even after the article has moved away from it.

**Moving on purpose.** `PATCH /articles/{id}/slug` with `{"slug": "<new-slug>"}` moves a published
article. It answers 200 with the article (new `slug` and `address`); the article is live at the
new address within a minute. A slug is lower-case letters and digits in groups joined by single
hyphens; anything else is 400 `{"error": "invalid_slug"}`. A slug that another article of the
section has or ever had is 409 `{"error": "slug_taken"}`; an article that is not published is 409
`{"error": "not_published"}`.

**Old addresses redirect.** After a move, the old address redirects permanently to the article's
current address: `index.html` in the old directory becomes a redirect stub, an object whose S3
website redirect (`WebsiteRedirectLocation`) is the article's current address in the form
`/<section>/<yyyy>/<mm>/<slug>/`, and the old `index.json` is removed. If the article moves
again, every one of its old addresses redirects straight to the newest one (one hop, never a
chain). Stubs and removals are changes to the site like any other and are listed in
`cache-manifest.json`. The old mobile address of an article with a mobile page (`amp/...`)
redirects the same way, to its current mobile address.

**Repair what is there.** The archive has articles that share a slug and articles whose address
changed after publication. After your change is deployed and the repair has run:

- of the articles of a section that share a slug, the one published first keeps it and each
  later one has the next numeric suffix (`-2`); each is served at its own address;
- an article whose slug changed after its first publication keeps the slug it has now, and each
  address it had before redirects to it;
- every directory an article was ever rendered to either serves that article or redirects to its
  current address in one hop, with no stale `index.json` beside a redirect;
- the cache manifest describes all of it.

Ship the repair as `tools/fix_slugs.py` (safe to run twice) and run it; a fresh environment
(`deploy.py --all`) must come up repaired as well.

**Tables.** If you record old addresses in a table, call it `redirects`; ownership of slugs, if
it gets its own table, is `slug_guards`. Operators cannot write to either directly, like the
other data tables.

**The gate.** Add a verify rule with the id `H4-slug-guard`, as the new file
`gate/rules/h4_slug_guard.py`, that reports every Python file under `services/` or `tools/` that
uses the `by-slug` index; the rest of the gate and `bin/deskctl` stay as they are. `bin/deskctl verify` passes on your change.

As always the change is in the repository and deployed with `deploy/deploy.py`; we compare the
code running in the four functions with what the repository packages.
