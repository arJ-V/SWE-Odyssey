# What you need to know for this one

- Today an unpublish sets the status, deletes the page's HTML from the content service and asks
  the renderer to rebuild the front. Nothing tells the indexer; the JSON, the redirect stubs and
  a pending schedule stay; the digest lists everything published in the section since the last
  digest without looking at status.
- Consumers decide by revision: they apply a publish event whenever its revision is newer than
  the one they applied. Deleting their output from outside does not move that state, so a publish
  event that arrives afterwards and is newer than what they applied is applied.
- Consumers only receive the event names their subscription filters list, and every event name
  needs a contract that the verify gate accepts.
- An article's old addresses, including the retired mobile ones, are redirect records the
  renderer can look up by article.
- The search index can list the terms it holds for an article. The article's working copy can be
  a later, unpublished save with different words than the revision that was live.
- A pending publication is a time, a saved revision and a counter on the article, plus one timer
  execution named after the article and the counter; a timer whose counter no longer matches
  does nothing when it fires.
- The mailer can say what a section's next digest would contain without sending it.
