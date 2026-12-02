"""The archive: bucket fp-archive, delivery stream telemetry-archive, fp-archiver on the telemetry stream."""

import support

ORDER = 50
BUCKET = "fp-archive"
DELIVERY_STREAM = "telemetry-archive"


def deploy() -> None:
    bucket_arn = support.ensure_bucket(BUCKET)
    policy = (support.REPO / "iam" / "fp-archive-delivery.json").read_text()
    role_arn = support.ensure_role("fp-archive-delivery-role", support.service_trust("firehose.amazonaws.com"),
                                   inline={"access": policy})
    support.ensure_delivery_stream(DELIVERY_STREAM, bucket_arn=bucket_arn, role_arn=role_arn, prefix="raw/")
    support.deploy_service("fp-archiver", "archiver", environment={"ARCHIVE_DELIVERY_STREAM": DELIVERY_STREAM})
    stream_arn = support.ensure_stream("telemetry", shards=2)
    support.ensure_mapping("fp-archiver", stream_arn, batch_size=50, StartingPosition="TRIM_HORIZON",
                           MaximumBatchingWindowInSeconds=1, MaximumRetryAttempts=3)
