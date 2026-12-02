"""Projector: function mf-projector on the prices table's stream; maintains price_cache."""

import functions
import support

ORDER = 40
BATCH_SIZE = 10


def deploy() -> None:
    for name in functions.of_component("projector"):
        functions.deploy(name)
    support.ensure_mapping("mf-projector", support.table_stream_arn("prices"), batch_size=BATCH_SIZE,
                           StartingPosition="LATEST")
