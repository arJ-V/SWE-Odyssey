"""Reading content events off a queue.

Queues subscribed to content-events with raw delivery get the event JSON as the message body;
the SNS message attributes (event, section, tags) arrive as SQS message attributes.
"""

import json

PUBLISHED = "ArticlePublished"


def parse_record(record):
    """The content event carried by one SQS record."""
    return json.loads(record["body"])


def records(batch):
    return batch.get("Records", [])
