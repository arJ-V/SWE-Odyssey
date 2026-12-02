"""nd-renderer: turns content events into static pages in the site bucket.

Invoked by the render-queue event source mapping with a batch of SQS records, each carrying one
content event (common/events.py).
"""

import pages
from common import events, log, revisions, site


def apply(event, writer):
    """Render the article an ArticlePublished event carries. Returns the directory written."""
    article = event["article"]
    directory = pages.write_article(article, writer)
    revisions.record("renderer", event["article_id"], event["revision"], path=directory)
    return directory


def handler(event, context):
    writer = site.SiteWriter()
    rendered = []
    try:
        for record in events.records(event):
            content_event = events.parse_record(record)
            if content_event.get("event") != events.PUBLISHED:
                log.warning("ignored event", event=content_event.get("event"))
                continue
            rendered.append(apply(content_event, writer))
    finally:
        writer.commit()
    log.info("rendered", count=len(rendered))
    return {"rendered": rendered}
