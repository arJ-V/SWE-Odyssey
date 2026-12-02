"""nd-indexer: keeps the search index (search_terms) in step with what is published, and answers
GET /search for ContentAPI.

Invoked by the search-queue event source mapping with a batch of SQS records, each carrying one
content event, or by API Gateway (Lambda proxy) for GET /search.
"""

import index
import search
from common import events, http, log, revisions


def apply(event):
    """Make the index reflect the article an ArticlePublished event carries."""
    terms = index.replace_article(event["article"])
    revisions.record("indexer", event["article_id"], event["revision"], terms=terms)


def handler(event, context):
    if "httpMethod" in event:
        try:
            return search.handle(event)
        except http.ApiError as exc:
            return http.error(exc)
    applied = 0
    for record in events.records(event):
        content_event = events.parse_record(record)
        if content_event.get("event") != events.PUBLISHED:
            log.warning("ignored event", event=content_event.get("event"))
            continue
        apply(content_event)
        applied += 1
    log.info("indexed", count=applied)
    return {"indexed": applied}
