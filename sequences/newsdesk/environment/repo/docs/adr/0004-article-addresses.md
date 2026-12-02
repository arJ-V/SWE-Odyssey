# 4. Article addresses

Status: accepted

## Context

An article's address is its section, the month it was first published and its slug. The slug is
derived from the headline (`common/text.py`). Other sites link to our addresses, and so do our own
newsletters and the search index.

## Decision

- A slug is unique within its section: two articles never share an address.
- An article's address is fixed when it is first published. Editing the headline afterwards
  changes what the page says, not where it lives.

## Consequences

Slug assignment belongs to the content service, at the point where an article goes live.
