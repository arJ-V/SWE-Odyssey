"""The artifact store: bucket sy-artifacts (builds/ and everything else the pipeline keeps)."""

import support

ORDER = 10
BUCKET = "sy-artifacts"


def deploy() -> None:
    support.ensure_bucket(BUCKET)
