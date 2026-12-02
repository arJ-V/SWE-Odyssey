"""Section digests: the articles of a section published since its last digest, one email per
subscriber. The window is kept per section in the digest_state table."""

from pathlib import Path

import audience
import senders
from common import aws, config, ddb, paths, store, timeutil

TEMPLATE = Path(__file__).resolve().parent / "templates" / "digest.txt"
EPOCH = "1970-01-01T00:00:00.000000Z"


def last_sent(section):
    response = aws.client("dynamodb").get_item(TableName=config.DIGEST_STATE_TABLE, Key={"section": {"S": section}})
    return (ddb.from_item(response.get("Item")) or {}).get("covered_until", EPOCH)


def pending(section):
    """The articles the section's next digest will list, oldest first."""
    rows = store.section_articles(section, after=last_sent(section), newest_first=False)
    return [row["live"] for row in rows if row.get("live")]


def entry(article):
    return f"- {article['title']}\n  {paths.public_url(paths.article_dir_of(article))}"


def compose(section, articles):
    listing = "\n".join(entry(article) for article in articles)
    return TEMPLATE.read_text(encoding="utf-8").format(section=section, count=len(articles), listing=listing)


def preview(section):
    articles = pending(section)
    return {"section": section, "articles": [a["article_id"] for a in articles],
            "body": compose(section, articles) if articles else None}


def send(section):
    articles = pending(section)
    if not articles:
        return {"section": section, "articles": [], "sent": 0}
    body = compose(section, articles)
    recipients = audience.subscribers(section)
    for recipient in recipients:
        senders.send(senders.DIGEST_SENDER, recipient, f"Newsdesk digest: {section}", body)
    covered = max(article["published_at"] for article in articles)
    state = {"section": section, "covered_until": covered, "sent_at": timeutil.now_iso(), "articles": len(articles)}
    aws.client("dynamodb").put_item(TableName=config.DIGEST_STATE_TABLE, Item=ddb.to_item(state))
    return {"section": section, "articles": [a["article_id"] for a in articles], "sent": len(recipients)}
