"""The label bucket `pg-labels` (route manifests and label files)."""

import support
from common import names

ORDER = 15


def deploy() -> None:
    support.ensure_bucket(names.LABEL_BUCKET)
