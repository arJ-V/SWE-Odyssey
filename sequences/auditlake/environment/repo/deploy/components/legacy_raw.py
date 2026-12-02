"""The legacy clear-text bucket: S3 `al-legacy-raw`, versioned (docs/runbooks/legacy-bucket.md)."""

import support

ORDER = 15
BUCKET = "al-legacy-raw"


def deploy() -> None:
    support.ensure_bucket(BUCKET, versioned=True)
