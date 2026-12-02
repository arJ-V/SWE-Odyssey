"""pg-enricher, its mapping to the `scan-events` stream, and the quarantine queue."""

import support
from common import names

ORDER = 40


def deploy() -> None:
    support.ensure_queue(names.QUARANTINE_QUEUE, {"MessageRetentionPeriod": "1209600"})
    support.ensure_service_function(names.ENRICHER, "enricher", timeout=60)
    support.ensure_mapping(names.ENRICHER, support.ensure_stream(names.STREAM), batch_size=100,
                           StartingPosition="TRIM_HORIZON")
