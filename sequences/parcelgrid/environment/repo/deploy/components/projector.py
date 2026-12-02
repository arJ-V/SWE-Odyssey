"""pg-projector on the table stream, and pg-rebuilder for `gridctl rebuild`."""

import support
from common import names

ORDER = 50


def deploy() -> None:
    stream_arn = support.table_stream_arn(names.TABLE)
    support.remove_mappings(names.PROJECTOR, stream_arn)
    support.ensure_service_function(names.PROJECTOR, "projector", timeout=180)
    support.ensure_mapping(names.PROJECTOR, stream_arn, batch_size=50, StartingPosition="LATEST")
    support.ensure_service_function(names.REBUILDER, "rebuilder", timeout=300, memory=256)
