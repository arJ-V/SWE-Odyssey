# What you need to know about this system

- A retention class is a number of seconds in the policy directory; an event type names its class in the
  taxonomy. Both are packaged into every function.
- Stored parts change only through the one shared change function. Today it knows how to replace an
  object. The decision record on changes also defines a kind for removed parts that nothing writes yet:
  the record keeps the object's hash, and a removed part must have no stored version left. A part's own
  index item is never changed or deleted.
- The bucket is versioned: overwriting or deleting leaves earlier versions readable. Each version has to
  be deleted by its id, and version listings are paged.
- Changes to data run inside the maintenance function; the gate rejects other code that writes to the
  lake or the index.
- A token is in use while some stored event holds it. The vault has a backup copy. Erased tokens stay
  as tombstones.
