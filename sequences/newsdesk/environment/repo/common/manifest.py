"""The cache manifest: nd-site/cache-manifest.json.

The CDN purger reads this file to learn which paths changed. It is one JSON document,

    {"entries": [{"path": "<key>", "op": "put", "etag": "<md5 of the object>", "at": "<time>"},
                 {"path": "<key>", "op": "delete", "at": "<time>"}, ...]}

appended to in the order changes were made. Several functions append at once, so an append is a
compare-and-swap on the object's ETag, retried until it lands.
"""

import json
import time

from botocore.exceptions import ClientError

from common import aws, config, paths, timeutil

_RETRIES = 40


def read():
    """(entries, etag) of the manifest; ([], None) when it does not exist yet."""
    try:
        response = aws.client("s3").get_object(Bucket=config.SITE_BUCKET, Key=paths.MANIFEST_KEY)
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return [], None
        raise
    return json.loads(response["Body"].read())["entries"], response["ETag"]


def entry(path, op, etag=None):
    record = {"path": path, "op": op, "at": timeutil.now_iso()}
    if etag is not None:
        record["etag"] = etag
    return record


def append(entries):
    """Add entries to the end of the manifest. Safe against concurrent appenders."""
    if not entries:
        return
    s3 = aws.client("s3")
    for attempt in range(_RETRIES):
        current, etag = read()
        body = json.dumps({"entries": current + list(entries)}, separators=(",", ":")).encode()
        condition = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
        try:
            s3.put_object(Bucket=config.SITE_BUCKET, Key=paths.MANIFEST_KEY, Body=body,
                          ContentType="application/json", **condition)
            return
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in ("PreconditionFailed", "ConditionalRequestConflict"):
                raise
        time.sleep(0.05 * (attempt + 1))
    raise RuntimeError("cache manifest is contended: append did not land")
