# What you need to know for this one

- Publishing fans out through a topic to one standard queue per consumer. Standard queues can
  deliver a message more than once and in any order, so the renderer and the indexer can see
  revision 2 after revision 3, or revision 3 twice.
- The house rule about revisions: every save increments an article's revision, every publish
  event carries the revision it describes, and a consumer may act on an event only if that
  revision is newer than the one it last applied for the article. Each consumer keeps "last
  applied" per article in a small state table. Today the consumers write that state and never
  look at it.
- "Newer" is judged against what the consumer itself applied, not against the article's current
  revision in the article store: the store also holds saves that nobody has published.
- An operator re-render sends the live revision again on purpose; such an event is marked and is
  applied although its revision is not newer.
- The object store keeps an object that was written without a content type as
  `binary/octet-stream`, whatever its name ends in.
- Every write to the site goes through one shared writer, and that writer is also what appends to
  the cache manifest. The team's verify gate rejects site writes made any other way.
- Shared library code is packaged into every function, so a change to it is only deployed when
  all the functions are.
