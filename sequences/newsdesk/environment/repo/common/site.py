"""Writes to the site bucket. The only module that puts or deletes objects in nd-site.

A SiteWriter collects what one invocation changes and records it in the cache manifest when
the invocation commits, so the manifest gets one append per invocation rather than one per object.

    site = SiteWriter()
    site.put(paths.html_key(directory), page)
    site.delete(old_key)
    site.commit()
"""

from botocore.exceptions import ClientError

from common import aws, config, manifest


def read(key):
    """The object's bytes, or None when there is no such object."""
    try:
        return aws.client("s3").get_object(Bucket=config.SITE_BUCKET, Key=key)["Body"].read()
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise


def list_keys(prefix=""):
    keys = []
    paginator = aws.client("s3").get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=config.SITE_BUCKET, Prefix=prefix):
        keys += [item["Key"] for item in page.get("Contents", [])]
    return keys


class SiteWriter:
    def __init__(self):
        self._entries = []

    def put(self, key, body):
        data = body.encode("utf-8") if isinstance(body, str) else body
        response = aws.client("s3").put_object(Bucket=config.SITE_BUCKET, Key=key, Body=data)
        self._entries.append(manifest.entry(key, "put", response["ETag"].strip('"')))

    def delete(self, key):
        aws.client("s3").delete_object(Bucket=config.SITE_BUCKET, Key=key)
        self._entries.append(manifest.entry(key, "delete"))

    def commit(self):
        entries, self._entries = self._entries, []
        manifest.append(entries)
        return len(entries)
