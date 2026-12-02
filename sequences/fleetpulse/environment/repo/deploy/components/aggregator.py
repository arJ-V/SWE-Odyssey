"""Per-minute aggregates: table readings_1m and fp-aggregator on the telemetry stream."""

import support

ORDER = 30


def deploy() -> None:
    support.ensure_table("readings_1m", "pk", sort="sk", ttl="expires_at")
    support.deploy_service("fp-aggregator", "aggregator", timeout=300)
    stream_arn = support.ensure_stream("telemetry", shards=2)
    support.ensure_mapping("fp-aggregator", stream_arn, batch_size=50, StartingPosition="TRIM_HORIZON",
                           MaximumBatchingWindowInSeconds=1, MaximumRetryAttempts=3)
