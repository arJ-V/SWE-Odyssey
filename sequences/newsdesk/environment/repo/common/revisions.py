"""What each consumer last applied, per article: the render_state table.

One item per (article, consumer). A consumer records the revision of the event it has just
applied, together with whatever it needs to remember about its own output.
"""

from common import aws, config, ddb, timeutil


def record(consumer, article_id, revision, **details):
    """Remember that `consumer` applied `revision` of the article."""
    item = {"article_id": article_id, "consumer": consumer, "revision": int(revision),
            "applied_at": timeutil.now_iso(), **details}
    aws.client("dynamodb").put_item(TableName=config.RENDER_STATE_TABLE, Item=ddb.to_item(item))
