"""Bulk imports: bucket mf-imports, its manifest notification to import-queue, function mf-importer."""

import functions
import support

ORDER = 50
BUCKET = "mf-imports"
QUEUE = "import-queue"


def deploy() -> None:
    support.ensure_bucket(BUCKET)
    url, arn, _ = support.ensure_queue(QUEUE, {"VisibilityTimeout": "150", "MessageRetentionPeriod": "86400"})
    support.allow_queue_sender(url, arn, "s3.amazonaws.com", f"arn:aws:s3:::{BUCKET}")
    # An import starts when its manifest arrives (the CSV is uploaded first).
    support.ensure_bucket_notification(BUCKET, {"QueueConfigurations": [{
        "Id": "manifest-uploaded", "QueueArn": arn, "Events": ["s3:ObjectCreated:*"],
        "Filter": {"Key": {"FilterRules": [{"Name": "prefix", "Value": "incoming/"},
                                           {"Name": "suffix", "Value": ".manifest.json"}]}}}]})
    for name in functions.of_component("importer"):
        functions.deploy(name)
    support.ensure_mapping("mf-importer", arn, batch_size=1)
