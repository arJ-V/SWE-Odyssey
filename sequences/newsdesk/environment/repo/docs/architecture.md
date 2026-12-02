# Architecture

## Components

Each row is one deploy component (`deploy/components/<name>.py`), deployed in this order.

| Component | Resources | What it does |
|---|---|---|
| `store` | DynamoDB `articles` (key `article_id`; indexes `by-section-date`, `by-slug`), `render_state` (key `article_id` + `consumer`) | Articles, and what each consumer last applied |
| `events` | SNS `content-events`; SQS `render-queue`, `search-queue`, `newsletter-queue`, each with a DLQ (`render-dlq`, ...) | Fan-out of content events |
| `renderer` | Lambda `nd-renderer`, S3 `nd-site` | Static HTML and JSON per article, mobile pages under `amp/`, `cache-manifest.json` |
| `indexer` | Lambda `nd-indexer`, DynamoDB `search_terms` (key `term` + `article_id`; index `by-article`) | Inverted index; answers `GET /search?q=` |
| `mailer` | Lambda `nd-mailer`, DynamoDB `subscribers` (key `section` + `email`), `digest_state`, SES sender identities | Breaking-news alerts and per-section digests |
| `content_api` | Lambda `nd-content`, REST API `ContentAPI` (stage `prod`) | Create, update, publish, unpublish |
| `seed` | - | Loads the archive in `seed/` once |

## An article's life

1. `POST /articles` creates a draft (`revision` 1). Every `PUT /articles/{id}` is a save and
   increments `revision`.
2. `POST /articles/{id}/publish` makes the saved working copy the live revision: the item keeps
   it as `live`, and the content service publishes an `ArticlePublished` event that carries the
   whole article as of that revision.
3. The topic delivers the event to the three queues according to
   `contracts/events/subscriptions.yaml`. Each consumer works from the event alone:
   - `nd-renderer` writes `<section>/<yyyy>/<mm>/<slug>/index.html` and `index.json` (and the
     mobile page for articles with `amp_enabled`) and records the change in the cache manifest;
   - `nd-indexer` replaces the article's entries in `search_terms`;
   - `nd-mailer` sends a breaking-news alert when the article is tagged `breaking`.
4. Digests are not event driven: when a digest is sent for a section, the mailer lists the
   articles of that section published since the previous digest.
5. `POST /articles/{id}/unpublish` takes the page down.

## Where state lives

| State | Owner | Notes |
|---|---|---|
| Working copy, `live` revision, status | `nd-content` | `status` is `draft`, `published` or `unpublished` |
| Applied revision per consumer and article | each consumer, in `render_state` | `docs/adr/0002-revisions.md` |
| Pages and the cache manifest | `nd-renderer` | `docs/adr/0003-output-paths-and-cache-manifest.md` |
| Search index | `nd-indexer` | `docs/search.md` |
| Sign-ups, digest window | `nd-mailer` | `docs/runbooks/newsletters.md` |

## The editorial API

Routes are listed in `api/routes.yaml`. Request and response bodies are JSON. Errors are
`{"error": "<code>", ...}` with a 4xx status.

| Route | Body | Answer |
|---|---|---|
| `POST /articles` | `section`, `title`, `body`; optional `summary`, `author`, `tags`, `amp_enabled` | 201, the article |
| `GET /articles/{id}` | | the article, with `status`, `live_revision` and, once published, `address` |
| `PUT /articles/{id}` | any editable fields | the article at its new `revision` |
| `POST /articles/{id}/publish` | | the article, `status` `published` |
| `POST /articles/{id}/unpublish` | | the article, `status` `unpublished` |
| `GET /sections/{section}/articles?limit=` | | the section's articles, newest first |
| `POST /sections/{section}/subscribers` | `email` | 201, the sign-up |
| `GET /search?q=&limit=` | | `{"query", "count", "results": [...]}` |

Sections are free-form lower-case names (`world`, `politics`, ...); a section exists as soon as
an article or a subscriber uses it.
