"""The scanner event stream `scan-events` (two shards; scanners partition by parcel id)."""

import support
from common import names

ORDER = 20
SHARDS = 2


def deploy() -> None:
    support.ensure_stream(names.STREAM, shards=SHARDS)
