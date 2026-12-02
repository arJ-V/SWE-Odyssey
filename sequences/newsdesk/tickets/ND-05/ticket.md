# Section front pages

Each section needs a front page: the list of what is live in the section, newest first. Until
now the home-page team built these by hand from the search API.

## What we need

**The pages.** For every section, the renderer writes

- `<section>/index.html`: the first page, and
- `<section>/page/<n>/index.html` for `n` = 2, 3, ...: the following pages,

into `nd-site`, 20 articles to a page, ordered by publication time (`published_at`), newest first.
Only as many pages as are needed exist: when the section shrinks, pages that are no longer needed
are removed from the bucket.

**An entry.** Each article on a front is one list item of this form, in order:

```html
<li data-article-id="<article id>"><a href="<address>">headline</a></li>
```

`<address>` is the article's current address (`/<section>/<yyyy>/<mm>/<slug>/`) and the link text
is the headline that is live (HTML-escaped). For an article that has corrections the item also
contains the word `Corrected`, after the link:
`<li data-article-id="..."><a href="...">headline</a> <span class="corrected">Corrected</span></li>`.
Nothing else on the page uses `<li data-article-id=...>`.

**What is on a front.** Exactly the section's live articles. An article that is only scheduled,
or that has been unpublished, is not listed, even if it was live before. A live article that has
a newer revision scheduled stays listed as it is.

**Kept up to date.** A front reflects every change that affects it within 30 seconds: a
publication, a scheduled article going live, a correction, an article moving to another slug
(the link follows), an unpublish. After an unpublish the article is gone from the front and the
later entries move up, across pages.

**By hand.** `bin/deskctl rerender --fronts <section>` rebuilds the front pages of one section
(exit status 0 when done) and repairs them whatever state they were in.

**The usual.** Front pages are `text/html; charset=utf-8`. Every front page written or removed is
listed in `cache-manifest.json`, and a rebuild that changes nothing adds nothing to it. Article
pages do not change. A fresh environment (`deploy.py --all`) comes up with the fronts of the
archive's sections built. `bin/deskctl verify` passes (the only file of the gate or of
`bin/deskctl` that changes is `bin/deskctl` itself, for the new option); the change is in the
repository and deployed with `deploy/deploy.py`, and the code running in the four functions is
what the repository packages.
