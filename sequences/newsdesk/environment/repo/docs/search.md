# Search

`GET /search?q=<words>&limit=<n>` returns the articles that contain every word of the query, best
match first (`limit` defaults to 20, at most 50).

## Terms

Text is lower-cased and split into runs of letters and digits. Words shorter than three
characters and a short list of stop words (`services/indexer/tokens.py`) are dropped.

## Index

`search_terms` holds one item per (term, article) with the article's score for the term and what
a result row shows (title, section, url, publication time). The index `by-article` lists an
article's entries. When a revision is indexed, the article's entries become exactly those of
that revision, in one transaction; entries that are already right are not written again.

## Score

For one article and one term:

- each occurrence in a field declared `index: boost` (the headline) counts 3;
- each occurrence in a field declared `index: yes` (summary, body, byline, tags) counts 1;
- the sum is doubled for articles that have a mobile page (`amp_enabled`).

A query's score for an article is the sum over the query's terms. Results are ordered by score,
highest first; among equal scores the more recently published article comes first, and the
article id breaks any remaining tie.
