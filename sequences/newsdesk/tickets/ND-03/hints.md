# What you need to know for this one

- An article field is declared in two places that must agree: the article schema and the field
  registry. The registry says, per field, which template block renders it, whether the indexer
  may read it (yes, no, or boost) and whether the mailer may. The verify gate fails when a schema
  field has no registry entry, when the block a field names does not exist or is not placed in
  the article page, and when indexer or mailer code reads a field the registry denies it.
- The content service checks every event against its contract before publishing, and the article
  inside it against the schema, which is closed: a field that is not in the schema cannot be
  published.
- The functions cannot read the registry at run time, so each consumer names the fields it uses
  in its own code.
- Consumers act on a publish event only if its revision is newer than the one they applied.
- The article page is assembled from block templates; a block that renders to nothing leaves no
  trace in the page.
- A route added to the API is not served until the API's release number is raised.
- The model and the shared library are packaged into every function.
