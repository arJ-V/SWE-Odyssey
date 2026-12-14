"""What the billing tests share: the fakes of tests/webhooks (DynamoDB with updates) and an object
store for the reports bucket; mv-billing loaded by its modules' plain names."""

from __future__ import annotations

from tests.indexer import indexer_env
from tests.webhooks import webhooks_env

TENANT = indexer_env.TENANT
OTHER = indexer_env.OTHER
asset = indexer_env.asset


class NoSuchKey(Exception):
    pass


class FakeObjects:
    """put_object, get_object, list_objects_v2 (prefix, pages of `page` keys) on one in-memory bucket."""

    class exceptions:  # noqa: N801 - as boto3 names it
        NoSuchKey = NoSuchKey

    def __init__(self, page: int = 1000):
        self.objects: dict[tuple[str, str], dict] = {}
        self.versions: dict[tuple[str, str], int] = {}
        self.page = page

    def put_object(self, Bucket, Key, Body, ContentType=None, **extra):
        self.objects[(Bucket, Key)] = {"Body": Body, "ContentType": ContentType, **extra}
        self.versions[(Bucket, Key)] = self.versions.get((Bucket, Key), 0) + 1
        return {}

    def get_object(self, Bucket, Key):
        import io
        if (Bucket, Key) not in self.objects:
            raise NoSuchKey(Key)
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)]["Body"])}

    def list_objects_v2(self, Bucket, Prefix="", ContinuationToken=None):
        keys = sorted(k for b, k in self.objects if b == Bucket and k.startswith(Prefix))
        start = int(ContinuationToken or 0)
        part = keys[start:start + self.page]
        answer = {"Contents": [{"Key": k} for k in part], "IsTruncated": start + self.page < len(keys)}
        if answer["IsTruncated"]:
            answer["NextContinuationToken"] = str(start + self.page)
        return answer

    def text(self, key: str, bucket: str = "mv-reports") -> str:
        return self.objects[(bucket, key)]["Body"].decode()


class Stack:
    def __init__(self):
        indexer_env.install()
        self.dynamo = webhooks_env.Dynamo()
        self.s3 = FakeObjects(page=3)
        from common import aws
        aws._clients.update(dynamodb=self.dynamo, s3=self.s3)
        self.profiles = indexer_env.Profiles()
        self.handler = indexer_env.load("billing")

    def close(self):
        indexer_env.unload("billing")
        self.profiles.close()
        indexer_env.uninstall()

    def tenant(self, tenant_id: str = TENANT, **fields) -> dict:
        record = dict({"tenant_id": tenant_id, "name": tenant_id.upper(), "plan": "studio",
                       "quota_bytes": 10 ** 6, "used_bytes": 0}, **fields)
        self.dynamo.put_plain("tenants", record)
        return record

    def store(self, *records: dict) -> None:
        for record in records:
            self.dynamo.put_plain("assets", record)

    def stored_tenant(self, tenant_id: str = TENANT) -> dict:
        return [t for t in self.dynamo.plain("tenants") if t["tenant_id"] == tenant_id][0]

    def run(self, **payload) -> dict:
        return self.handler.handler(payload, None)
