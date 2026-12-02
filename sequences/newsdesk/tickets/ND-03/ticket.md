# Corrections

When we get something wrong we correct the article and say so. Today the note is typed into the
body by hand, in whatever form the editor likes, and it shows up in search results. We want
corrections to be a proper part of an article.

## What we need

**The field.** An article gets `corrections`: a list of `{"at": "<time>", "text": "<what was
corrected>"}`, oldest first. It cannot be set through `POST /articles` or `PUT /articles/{id}`.

**The route.** `POST /articles/{id}/corrections` with `{"text": "..."}` appends one correction
(`at` is the time of the call, in the house timestamp format) to a published article and
publishes the result at once: the article's `revision` goes up by one and that revision is live.
It answers 201 with the article, `corrections` included. A missing or empty `text` is 400
`{"error": "invalid_field", "field": "text"}`; an article that is not published is 409
`{"error": "not_published"}`.

**The page.** The article page shows the corrections in an element with class `corrections` that
contains the heading `Corrections` and every correction's text, newest first. `index.json`
carries `corrections` as the list of `{at, text}`.

**Search.** The wording of a correction is not searchable: a word that appears only in a
correction does not find the article. Everything that finds the article today still does.

**Newsletter.** In a section digest, the line of an article that has corrections ends with
` [Corrected]` right after the headline (`- <headline> [Corrected]`). Lines of other articles are
unchanged.

**Everything else stays put.** An article without corrections renders exactly as before: its
`index.html` and `index.json` are byte-for-byte what they are today, and pages nobody touched are
not rewritten.

`bin/deskctl verify` passes (neither `gate/` nor `bin/deskctl` changes), and the change is in the repository and deployed with
`deploy/deploy.py` (we compare the code running in the four functions with what the repository
packages).
