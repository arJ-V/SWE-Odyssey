# newsdesk

<!-- sequence: newsdesk | ticket prefix: ND | tool: deskctl -->

| | |
|---|---|
| Sequence id | `newsdesk` |
| Ticket prefix | `ND` |
| Tool | `deskctl` |
| LocalStack services | `apigateway,dynamodb,iam,lambda,logs,s3,ses,sns,sqs,stepfunctions,sts` |
| Time budget | 1800 s per ticket |

The publishing back end of a news site. Editors save and publish articles; publishing fans out
to a static renderer, a search indexer and a newsletter mailer. The sequence fixes stale pages,
adds scheduled publishing, a new content field, slug rules and section fronts, removes an old
page format, and ends with a takedown that has to reach everything added before it.

## Components at the base

| Component | Resources | Role |
|---|---|---|
| `content_api` | REST API `ContentAPI` (stage `prod`), Lambda `nd-content` | Create, update, publish, unpublish |
| `store` | DynamoDB `articles` (PK `article_id`; GSI `by-section-date`, GSI `by-slug`), `render_state` | Articles and revisions |
| `events` | SNS `content-events`, SQS `render-queue`, `search-queue`, `newsletter-queue` (each with a DLQ) | Fan-out |
| `renderer` | Lambda `nd-renderer`, S3 `nd-site` | Static HTML and JSON per article; `cache-manifest.json` |
| `amp` | Templates and output under `/amp/` in `nd-site` | Old mobile page format |
| `indexer` | Lambda `nd-indexer`, DynamoDB `search_terms` (PK `term`, SK `article_id`) | Inverted index; `GET /search?q=` |
| `mailer` | Lambda `nd-mailer`, SES identities, DynamoDB `subscribers` | Per-section newsletters |

Operator scripts in `tools/`: `publish.py`, `seed.py`. Seed: 5 sections, 200 published
articles, 40 subscribers.

## House mechanisms (build into the base)

- **H1 Content model.** `model/article.schema.json` defines an article. `model/fields.yaml` says,
  for each field, how the renderer, the indexer and the mailer treat it (`render: template
  block`, `index: yes|no|boost`, `mail: yes|no`). `deskctl verify` fails if a schema field is
  missing from `fields.yaml`, if a declared template block does not exist, or if the indexer or
  mailer reads a field declared `no`.
- **H2 Revisions.** Every save increments `revision`. A publish event carries
  `(article_id, revision)`. Consumers must act on an event only if its revision is newer than
  what they last applied, recorded in `render_state` (one item per consumer and article).
- **H3 Output paths.** An article renders to `/<section>/<yyyy>/<mm>/<slug>/index.html` and
  `.json`, built by `common/paths.py`. Every write or delete in `nd-site` appends the path to
  `cache-manifest.json` through `common/manifest.py`.
- **H4 Slugs.** A slug is unique within a section and is fixed at first publish. The base
  enforces neither; ND-04 introduces enforcement, after which `verify` checks for the guard.
- **H5 Events.** `content-events` messages carry attributes `event`, `section`, and `tags`
  (string array). Schemas in `contracts/events/`.

`deskctl` subcommands at the base: `deploy`, `verify`, `rerender`, `show-article`.

## Platform facts

| ID | Fact | Fallback if the emulator does not show it |
|---|---|---|
| P1 | Standard SQS queues deliver at least once and in no guaranteed order | Verifier delivers revisions in reverse order directly to the queue |
| P2 | `PutObject` without a content type stores `binary/octet-stream` | None |
| P3 | A GSI read is eventually consistent and cannot enforce uniqueness | None; uniqueness check uses guard items regardless |
| P4 | A Step Functions `Wait` on a timestamp needs ISO-8601 with a zone; a past time proceeds at once; a running execution's input cannot be changed | None |
| P5 | SNS filter policies on a string-array attribute match if any element matches; without raw delivery the SQS body is an SNS envelope | None |
| P6 | SES refuses to send from an identity that has not been verified | `nd-mailer` checks a `verified_senders` list itself |
| P7 | `Limit` on a query is applied before the filter expression | None |
| P8 | `StartExecution` with a used name and different input fails | None |

## Chain

| ID | Kind | Title | Builds on |
|---|---|---|---|
| ND-01 | debug | Readers see old versions of updated articles | base |
| ND-02 | feature | Scheduled publishing | ND-01 |
| ND-03 | feature | Corrections | ND-01 |
| ND-04 | debug | Duplicate slugs and broken links | ND-01 |
| ND-05 | feature | Section front pages | ND-02, ND-03, ND-04 |
| ND-06 | debug | Breaking-news emails are not sent | ND-03 |
| ND-07 | removal | Retire the old mobile pages | ND-03, ND-04, ND-05 |
| ND-08 | incident | A takedown that must be complete | all |

Ticket specifications are in `tickets/`, one file per ticket.
