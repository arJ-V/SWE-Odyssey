# What you need to know for this one

- A field lives in the article schema, in the field registry and in the code of every consumer
  the registry names. The verify gate fails if the registry has an entry for a field the schema
  does not define, or the other way round.
- The content service checks the article inside every event against the schema, which is closed.
  Once a field is out of the schema, a stored article that still carries it cannot be published
  or re-rendered.
- The API currently drops fields it does not know without saying so.
- Old addresses redirect through redirect records: one record per old directory, naming the
  article. Every time the renderer renders an article it rewrites the stubs of all the article's
  records to point at its current address, and the writes are in the cache manifest. Operators
  cannot write or delete site objects themselves.
- The search index stores scores; changing how scores are computed changes nothing for articles
  already indexed until they are indexed again.
- The seed archive still carries the flag and is loaded through the functions by the seed
  component, which also runs the address repair.
- Operator work is an operation of the owning function plus a small tool.
