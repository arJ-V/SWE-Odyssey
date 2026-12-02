"""The single table `parcelgrid` (with its stream, index and expiry attribute) and the expiry sweep."""

import support
from common import names

ORDER = 10


def deploy() -> None:
    support.ensure_table(names.TABLE, "PK", sort="SK",
                         indexes=[{"name": names.INDEX, "key": "GSI1PK", "sort": "GSI1SK"}],
                         stream="NEW_AND_OLD_IMAGES", ttl="expires_at")
    support.ensure_service_function(names.JANITOR, "janitor", timeout=120)
