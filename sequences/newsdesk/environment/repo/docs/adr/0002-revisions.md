# 2. Revisions order everything downstream

Status: accepted

## Context

Publishing is asynchronous. The queues between the topic and the consumers are standard SQS
queues: a message can be delivered more than once and messages are not guaranteed to arrive in
the order they were sent. Time stamps from different functions are not a safe way to order two
versions of an article.

## Decision

- Every save increments the article's `revision`. A content event carries `article_id` and the
  `revision` it describes, together with the whole article as of that revision.
- A consumer acts on an event only if its revision is newer than the one the consumer last
  applied for that article. What a consumer last applied is recorded in `render_state`, one item
  per consumer and article, through `common/revisions.py`. An event that is not newer is
  acknowledged and skipped.
- An operator can ask for the live revision to be applied again (`deskctl rerender`); such an
  event is marked `rerender` and is applied although its revision is not newer. It is never a way
  to apply an older revision.

## Consequences

Consumers must be idempotent per `(article_id, revision)`. Anything that needs "the latest" asks
`render_state`, never the wall clock and never the articles table, which already holds saves that
have not been published.
