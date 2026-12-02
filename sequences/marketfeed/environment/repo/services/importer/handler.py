"""mf-importer: bulk price imports.

An import is a CSV in s3://mf-imports/incoming/ plus `<name>.manifest.json`; the manifest's
arrival puts a message on import-queue, which invokes this function (docs/adr/0004-import-manifest.md).
Every import leaves an item in import_runs.
"""

from runtime import layers

layers.load()

import json  # noqa: E402
from urllib.parse import unquote_plus  # noqa: E402

from common import config, log  # noqa: E402

import importer  # noqa: E402


def handle(event, context):
    results = []
    for message in event.get("Records", []):
        notification = json.loads(message["body"])
        for record in notification.get("Records", []):
            key = unquote_plus(record["s3"]["object"]["key"])
            if not key.endswith(config.MANIFEST_SUFFIX):
                continue
            result = importer.run(record["s3"]["bucket"]["name"], key)
            log.emit("import", **result)
            results.append(result)
    return {"imports": results}
