"""Names of the resources newsdesk runs on. One place, so services, tools and the deploy agree."""

import os

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")

ARTICLES_TABLE = "articles"
RENDER_STATE_TABLE = "render_state"
SEARCH_TABLE = "search_terms"
SUBSCRIBERS_TABLE = "subscribers"
DIGEST_STATE_TABLE = "digest_state"

SECTION_DATE_INDEX = "by-section-date"
SLUG_INDEX = "by-slug"
TERMS_BY_ARTICLE_INDEX = "by-article"

SITE_BUCKET = "nd-site"
EVENTS_TOPIC = "content-events"

CONTENT_FUNCTION = "nd-content"
RENDERER_FUNCTION = "nd-renderer"
INDEXER_FUNCTION = "nd-indexer"
MAILER_FUNCTION = "nd-mailer"

API_NAME = "ContentAPI"
API_STAGE = "prod"

# Public origin of the rendered site (links in pages, feeds and mail).
SITE_ORIGIN = "https://newsdesk.invalid"
