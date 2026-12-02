# 1. One content model, one registry of how fields are used

Status: accepted

## Context

An article is edited in one place and consumed in three: the renderer shows it, the indexer makes
it searchable, the mailer quotes it. Twice we shipped a new field that one consumer handled and
another silently ignored, and once a field that was never meant to leave the newsroom ended up in
search results.

## Decision

- `model/article.schema.json` is the definition of an article. The API accepts only fields it
  defines, and the content service refuses to publish an event whose article does not satisfy it.
- `model/fields.yaml` has one entry per content field and says how each consumer treats it:
  `render` names the template block that shows the field (or `none`), `index` is `yes`, `no` or
  `boost`, `mail` is `yes` or `no`. Bookkeeping fields are listed under `system`.
- The Lambda runtime cannot read YAML, so consumers name the fields they use in code. `deskctl
  verify` holds the code to the registry: a schema field without an entry, an entry without a
  schema field, a `render` block that does not exist or is not placed in the article page, and
  indexer or mailer code that reads a field declared `no` are all findings.

## Consequences

Adding, changing or removing a field is a change to the schema, the registry and every consumer
the registry says is involved, in one commit.
