"""Client of lmstore, the team's object store (an S3-compatible service; docs/runbooks/store.md).

One bucket, ``nanolm``:

* ``cas/<sha256>``: every artifact, content-addressed. Written only through
  :func:`nanolm.registry.artifacts.put`, which also writes the registry row (ADR 0002). A blob is
  never overwritten: if the key exists, the put is a dedupe hit.
* ``raw/<source>/<date>/...``: raw drops as the sources delivered them, with a ``manifest.json`` per
  drop. Read-only for everything in this repository.

Rehearsals (``lmctl deploy --rehearse``) work on a clone bucket ``nanolm--rh-<id>``; set
``NANOLM_BUCKET`` to point a command at one.
"""

from __future__ import annotations

import io
import json
import urllib.parse
import urllib.request
from typing import Iterator

from minio import Minio
from minio.error import S3Error

from nanolm.registry import credentials


class StoreError(RuntimeError):
    pass


class Store:
    def __init__(self, endpoint: str, access_key: str, secret_key: str, bucket: str):
        parsed = urllib.parse.urlsplit(endpoint)
        self.endpoint = endpoint.rstrip("/")
        self.bucket = bucket
        self.client = Minio(parsed.netloc, access_key=access_key, secret_key=secret_key,
                            secure=parsed.scheme == "https", region="us-east-1")

    @classmethod
    def from_env(cls, bucket: str | None = None) -> "Store":
        p = credentials.store_params()
        return cls(p["endpoint"], p["access_key"], p["secret_key"], bucket or p["bucket"])

    # --- reads ---------------------------------------------------------------------------------

    def get(self, key: str) -> bytes:
        try:
            response = self.client.get_object(self.bucket, key)
        except S3Error as exc:
            raise StoreError(f"{self.bucket}/{key}: {exc.code}") from None
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def get_range(self, key: str, offset: int, length: int) -> bytes:
        response = self.client.get_object(self.bucket, key, offset=offset, length=length)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def exists(self, key: str) -> bool:
        try:
            self.client.stat_object(self.bucket, key)
            return True
        except S3Error as exc:
            if exc.code in ("NoSuchKey", "NoSuchObject", "ResourceNotFound"):
                return False
            raise

    def stat(self, key: str) -> dict | None:
        try:
            st = self.client.stat_object(self.bucket, key)
        except S3Error as exc:
            if exc.code in ("NoSuchKey", "NoSuchObject", "ResourceNotFound"):
                return None
            raise
        return {"key": key, "size": st.size, "etag": st.etag,
                "last_modified": st.last_modified.strftime("%Y-%m-%dT%H:%M:%SZ") if st.last_modified else "",
                "meta": {k.lower().removeprefix("x-amz-meta-"): v for k, v in (st.metadata or {}).items()
                         if k.lower().startswith("x-amz-meta-")}}

    def list(self, prefix: str = "", recursive: bool = True) -> Iterator[dict]:
        for obj in self.client.list_objects(self.bucket, prefix=prefix, recursive=recursive):
            yield {"key": obj.object_name, "size": obj.size or 0, "is_dir": obj.is_dir,
                   "last_modified": obj.last_modified.strftime("%Y-%m-%dT%H:%M:%SZ") if obj.last_modified else ""}

    def get_json(self, key: str):
        return json.loads(self.get(key))

    # --- writes --------------------------------------------------------------------------------

    def put_new(self, key: str, data: bytes, content_type: str = "application/octet-stream",
                meta: dict | None = None) -> bool:
        """Create ``key`` unless it exists; True if written, False on a dedupe hit (same key).

        Content-addressed keys name their bytes, so an existing key already holds them.
        """
        if self.exists(key):
            return False
        self.client.put_object(self.bucket, key, io.BytesIO(data), len(data), content_type=content_type,
                               metadata={k: str(v) for k, v in (meta or {}).items()})
        return True

    def delete(self, key: str) -> None:
        self.client.remove_object(self.bucket, key)

    # --- buckets -------------------------------------------------------------------------------

    def make_clone(self, label: str) -> "Store":
        """A rehearsal bucket ``<bucket>--<label>``: a snapshot of this bucket, independent from then on."""
        name = f"{self.bucket}--{label}"
        if not self.client.bucket_exists(name):
            self.client.make_bucket(name)
        clone = Store.__new__(Store)
        clone.endpoint, clone.bucket, clone.client = self.endpoint, name, self.client
        return clone

    def drop_bucket(self) -> None:
        for obj in self.list(""):
            self.client.remove_object(self.bucket, obj["key"])
        self.client.remove_bucket(self.bucket)

    # --- the store's own report ----------------------------------------------------------------

    def usage(self) -> dict:
        with urllib.request.urlopen(self.endpoint + "/_blob/usage", timeout=10) as response:
            return json.loads(response.read())


_store: Store | None = None


def default() -> Store:
    global _store
    if _store is None:
        _store = Store.from_env()
    return _store


def set_default(store: Store | None) -> None:
    global _store
    _store = store
