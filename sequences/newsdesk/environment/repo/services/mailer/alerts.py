"""Breaking-news alerts: one email per subscriber of the article's section, as soon as an article
tagged `breaking` goes live."""

from pathlib import Path

from botocore.exceptions import ClientError

import audience
import senders
from common import log, paths, revisions

TEMPLATE = Path(__file__).resolve().parent / "templates" / "alert.txt"
BREAKING_TAG = "breaking"


def handle(event):
    """Send the alert for one content event. Returns the number of emails sent."""
    article = event["article"]
    if BREAKING_TAG not in article.get("tags", []):
        return 0
    subject = f"Breaking: {article['title']}"
    body = TEMPLATE.read_text(encoding="utf-8").format(
        title=article["title"], summary=article.get("summary", ""),
        url=paths.public_url(paths.article_dir_of(article)))
    sent = 0
    for recipient in audience.subscribers(article["section"]):
        try:
            senders.send(senders.BREAKING_SENDER, recipient, subject, body)
            sent += 1
        except ClientError as exc:
            log.warning("alert not sent", recipient=recipient, error=exc.response["Error"]["Code"])
    revisions.record("mailer", event["article_id"], event["revision"], alerts=sent)
    return sent
