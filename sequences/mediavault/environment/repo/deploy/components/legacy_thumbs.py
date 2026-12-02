"""The first release's thumbnail store: bucket mv-legacy-thumbs and its change feed.

Small thumbnails (profile thumb_small) are still written here. Object changes are announced on
the queue legacy-thumbs-events, which the old CDN purge job used to read.
"""

import support

ORDER = 32
BUCKET = "mv-legacy-thumbs"
FEED = "legacy-thumbs-events"


def deploy():
    bucket_arn = support.ensure_bucket(BUCKET, versioned=True)
    url, arn, _ = support.ensure_queue(FEED, {"MessageRetentionPeriod": "86400"})
    support.allow_queue_sender(url, arn, "s3.amazonaws.com", bucket_arn)
    support.ensure_bucket_notification(BUCKET, {"QueueConfigurations": [
        {"Id": "thumb-changes", "QueueArn": arn, "Events": ["s3:ObjectCreated:*", "s3:ObjectRemoved:*"]}]})
