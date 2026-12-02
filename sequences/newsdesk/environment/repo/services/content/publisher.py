"""Publishing content events to the content-events topic.

Every event is checked against its contract (contracts/events/) before it leaves, and carries
the message attributes subscriptions filter on (contracts/events/attributes.yaml).
"""

import json

from common import aws, config, contract, events, log, timeutil


def _attributes(event_name, article):
    attributes = {
        "event": {"DataType": "String", "StringValue": event_name},
        "section": {"DataType": "String", "StringValue": article["section"]},
    }
    if article.get("tags"):
        attributes["tags"] = {"DataType": "String", "StringValue": ",".join(article["tags"])}
    return attributes


def article_published(article, *, rerender=False):
    """Announce that `article` (an article document) is the live revision."""
    message = {"event": events.PUBLISHED, "article_id": article["article_id"], "revision": article["revision"],
               "section": article["section"], "emitted_at": timeutil.now_iso(), "article": article}
    if rerender:
        message["rerender"] = True
    contract.validate(events.PUBLISHED, message)
    aws.client("sns").publish(TopicArn=aws.topic_arn(config.EVENTS_TOPIC), Message=json.dumps(message),
                              MessageAttributes=_attributes(events.PUBLISHED, article))
    log.info("published event", event=events.PUBLISHED, article_id=article["article_id"], revision=article["revision"])
    return message
