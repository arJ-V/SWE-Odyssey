"""The audit stream: Kinesis `audit-stream`, one shard, records keyed by tenant."""

import support

ORDER = 10
STREAM = "audit-stream"


def deploy() -> None:
    support.ensure_stream(STREAM, shards=1)
