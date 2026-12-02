"""The collector: Lambda `al-collector` and its event source mapping on `audit-stream`."""

import support

ORDER = 30
STREAM = "audit-stream"


def deploy() -> None:
    support.deploy_service("collector")
    stream_arn = support.ensure_stream(STREAM)
    support.ensure_mapping("al-collector", stream_arn, batch_size=500, StartingPosition="TRIM_HORIZON",
                           MaximumBatchingWindowInSeconds=1, MaximumRetryAttempts=3)
