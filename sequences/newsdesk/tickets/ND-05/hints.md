# What you need to know for this one

- A section's articles are listed by an index on section and publication time. That index holds
  every article that has a publication time: live ones, unpublished ones, and articles that were
  unpublished and then scheduled again. An article that is only scheduled and was never live has
  no publication time and is not in the index.
- DynamoDB applies a query's limit before its filter: asking for 20 items with a filter on status
  returns fewer than 20 whenever non-live articles are among the 20 it read.
- What is live is the article's published revision, kept beside the working copy; headline, slug
  and corrections on a front must come from there.
- Everything that goes live reaches the renderer as an ordinary publish event: publications,
  scheduled releases, corrections and slug moves (each is published as a new revision). An
  unpublish sends no event; the content service takes the page down itself.
- All site writes go through the shared writer (content types, unchanged writes skipped, manifest
  entries) and site keys are built in the shared paths module; the verify gate rejects anything
  else.
- The seed loader hands the whole archive to the renderer directly, in batches.
- Shared library code is packaged into every function.
