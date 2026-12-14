"""The stream of changes to the catalog's `assets` table, and the functions that consume it.

Not a component (deploy.py skips modules whose names start with `_`): the components whose
functions follow the catalog (`indexer`, `edge`) call it, so that deploying either one alone
leaves the stream enabled and its own consumer attached.

- **The stream.** `ensure()` enables the table's stream with VIEW if it is off and returns its ARN.
  A stream with another view type is not changed: changing it means a new stream, and every
  consumer would have to move to it in the same deploy. That is a decision for a change of its
  own (docs/adr/0016-search.md, "Consequences"), so the deploy stops and says so.
- **Consumers.** `ensure_consumer()` attaches a function to the current stream and detaches it
  from any earlier stream of the table (a table recreated in a fresh environment gets a new
  stream; a mapping on the old one would never deliver again).

**Keys only.** A record of the stream names the asset that changed and carries none of its
attributes (KEYS_ONLY): consumers read the record itself (common/asset_changes.py says why). A
record is therefore a few hundred bytes however large the asset's item is, and a batch of BATCH
records is far under the 6 MB a Lambda invocation may carry. With both images, a record of an
item near DynamoDB's 400 KB limit is 800 KB; batches would have to stay under eight records to be
deliverable at all, and a release step that changes a thousand records would cost a consumer two
hundred invocations instead of ten.
"""

from __future__ import annotations

import time

import support

TABLE = "assets"
VIEW = "KEYS_ONLY"
BATCH = 100
STREAM_MARK = f":table/{TABLE}/stream/"


class StreamError(RuntimeError):
    pass


def ensure(timeout: float = 60) -> str:
    """Enable the stream when it is off; return the current stream's ARN."""
    ddb = support.client("dynamodb")
    table = ddb.describe_table(TableName=TABLE)["Table"]
    spec = table.get("StreamSpecification") or {}
    if spec.get("StreamEnabled"):
        if spec.get("StreamViewType") != VIEW:
            raise StreamError(f"the {TABLE} stream has view type {spec.get('StreamViewType')}, not {VIEW}; "
                              "its consumers would all have to move to a new stream (see this module)")
    else:
        ddb.update_table(TableName=TABLE, StreamSpecification={"StreamEnabled": True, "StreamViewType": VIEW})
        support.log(f"enabled the {TABLE} stream ({VIEW})")
    deadline = time.monotonic() + timeout
    while True:
        table = ddb.describe_table(TableName=TABLE)["Table"]
        arn = table.get("LatestStreamArn")
        if arn and table.get("TableStatus") == "ACTIVE":
            return arn
        if time.monotonic() > deadline:
            raise StreamError(f"the {TABLE} stream did not become available in {timeout:.0f}s")
        time.sleep(1)


def ensure_consumer(function: str, stream_arn: str, *, batch_size: int = BATCH, retries: int = 5) -> str:
    """Attach `function` to the stream (from its oldest record, answering per item) and detach it
    from earlier streams of the table. Returns the mapping's UUID."""
    lam = support.client("lambda")
    for mapping in lam.list_event_source_mappings(FunctionName=function).get("EventSourceMappings", []):
        source = mapping.get("EventSourceArn") or ""
        if STREAM_MARK in source and source != stream_arn:
            lam.delete_event_source_mapping(UUID=mapping["UUID"])
            support.log(f"detached {function} from an earlier {TABLE} stream")
    return support.ensure_mapping(
        function, stream_arn, batch_size=batch_size, response_types=["ReportBatchItemFailures"],
        StartingPosition="TRIM_HORIZON", MaximumBatchingWindowInSeconds=1, MaximumRetryAttempts=retries,
        BisectBatchOnFunctionError=True)
