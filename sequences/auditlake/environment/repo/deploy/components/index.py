"""The manifest of the lake: DynamoDB `lake_index` (pk `<date>#<tenant>`, sort key `part`)."""

import support

ORDER = 10
TABLE = "lake_index"


def deploy() -> None:
    support.ensure_table(TABLE, "pk", sort="part")
