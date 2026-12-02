# What you need to know for this one

- Slugs are derived from the headline on every save, and uniqueness is checked by looking the
  slug up in a secondary index before writing. An index read is eventually consistent and cannot
  enforce anything: two writers can both find a slug free. Only a conditional write on a table's
  own key, in the same transaction as the article, can.
- The index only knows the slug an article has now. An address an article has left looks free
  to it.
- Operators cannot write to the data tables or the site bucket. A data repair is an operation of
  the function that owns the data, called by a small tool; the seed loader works the same way,
  and the seed component is the place where a fresh environment gets its data.
- The renderer knows an article only from its publish events and acts only on a revision newer
  than the one it applied (or on a marked re-render). It cannot know where an article used to
  live unless something it can read tells it.
- All site writes go through the shared writer, which records them in the cache manifest; site
  keys are built in one shared module. The verify gate checks both.
- A directory in the bucket whose JSON names an article that now lives elsewhere is an old
  address of that article.
- A route added to the API is not served until the API's release number is raised. A verify rule
  is one file in the gate's rules directory.
