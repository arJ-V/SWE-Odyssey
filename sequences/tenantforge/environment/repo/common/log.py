"""One JSON object per log line, so `aws logs tail` output can be filtered with jq."""

import json
import sys
import time


def log(event: str, **fields) -> None:
    record = {"at": round(time.time(), 3), "event": event}
    record.update(fields)
    print(json.dumps(record, default=str), file=sys.stderr, flush=True)
