"""What the export's tests share: shares_env's stack (fake catalog, the real delivery function as
the origin) plus an object store and Step Functions, a delivery link that reads that store, catalog
records whose keys follow the grammar, and `run()`, which takes an export through the machine's
states in the machine's order (tests/export/test_component.py checks that order against the
definition).
"""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from urllib.parse import quote, unquote

from botocore.exceptions import ClientError

from common import aws, keys, profiles
from tests.shares import shares_env

TENANT = shares_env.TENANT


class Store:
    """S3: objects with the parameters they were written with; listing with Prefix/Delimiter."""

    def __init__(self):
        self.objects: dict[tuple[str, str], dict] = {}

    def put_object(self, Bucket, Key, Body, ContentType="binary/octet-stream", **params):
        self.objects[(Bucket, Key)] = dict(params, Body=bytes(Body), ContentType=ContentType)
        return {}

    def _get(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": Key}}, "GetObject")
        return self.objects[(Bucket, Key)]

    def get_object(self, Bucket, Key):
        import io
        return {"Body": io.BytesIO(self._get(Bucket, Key)["Body"])}

    def head_object(self, Bucket, Key):
        try:
            return {"ContentLength": len(self._get(Bucket, Key)["Body"])}
        except ClientError:
            raise ClientError({"Error": {"Code": "404", "Message": Key}}, "HeadObject") from None

    def list_objects_v2(self, Bucket, Prefix="", Delimiter=None, ContinuationToken=None, MaxKeys=2):
        names = sorted(k for b, k in self.objects if b == Bucket and k.startswith(Prefix))
        if Delimiter:
            folders = sorted({Prefix + n[len(Prefix):].split(Delimiter, 1)[0] + Delimiter
                              for n in names if Delimiter in n[len(Prefix):]})
            return {"CommonPrefixes": [{"Prefix": f} for f in folders], "IsTruncated": False}
        start = int(ContinuationToken or 0)
        page = names[start:start + MaxKeys]                 # small pages, so paging is exercised
        more = start + MaxKeys < len(names)
        answer = {"Contents": [{"Key": n} for n in page], "IsTruncated": more}
        if more:
            answer["NextContinuationToken"] = str(start + MaxKeys)
        return answer

    def delete_objects(self, Bucket, Delete):
        for entry in Delete["Objects"]:
            self.objects.pop((Bucket, entry["Key"]), None)
        return {}

    def generate_presigned_url(self, ClientMethod, Params, ExpiresIn):
        return f"store://{Params['Bucket']}/{quote(Params['Key'], safe='')}?expires={ExpiresIn}"

    def read_link(self, url: str) -> bytes:
        bucket, rest = url[len("store://"):].split("/", 1)
        return self._get(bucket, unquote(rest.split("?", 1)[0]))["Body"]


class Machines:
    def __init__(self):
        self.executions: dict[str, dict] = {}

    def start_execution(self, stateMachineArn, name, input):
        arn = stateMachineArn.replace(":stateMachine:", ":execution:") + ":" + name
        if arn in self.executions:
            raise ClientError({"Error": {"Code": "ExecutionAlreadyExists", "Message": name}}, "StartExecution")
        self.executions[arn] = {"name": name, "status": "RUNNING", "input": json.loads(input), "machine": stateMachineArn}
        return {"executionArn": arn}

    def describe_execution(self, executionArn):
        if executionArn not in self.executions:
            raise ClientError({"Error": {"Code": "ExecutionDoesNotExist", "Message": executionArn}}, "DescribeExecution")
        return {"status": self.executions[executionArn]["status"]}

    def get_paginator(self, name):
        assert name == "list_executions", name
        outer = self

        class Pages:
            def paginate(self, stateMachineArn, statusFilter=None):
                yield {"executions": [{"name": e["name"]} for e in outer.executions.values()
                                      if e["machine"] == stateMachineArn and (statusFilter in (None, e["status"]))]}
        return Pages()


class Stack(shares_env.Stack):
    def __init__(self):
        super().__init__("export")
        self.s3 = Store()
        self.sfn = Machines()
        aws._clients["s3"] = self.s3
        aws._clients["stepfunctions"] = self.sfn
        self.tasks = sys.modules["tasks"]
        self.layout = sys.modules["layout"]
        self.fetch = sys.modules["fetch"]
        self.fetch.download = lambda url, label: self._download(url, label)
        self.unreadable: set[str] = set()

    def _download(self, url, label):
        if any(part in unquote(url) for part in self.unreadable):
            raise self.fetch.Unreadable(f"{label}: the link answered HTTP 403")
        data = self.s3.read_link(url)
        return data, hashlib.sha256(data).hexdigest()

    def asset(self, tenant_id: str = TENANT, *, media: str = "video", state: str = "ready", **extra) -> dict:
        """A record whose keys follow the grammar, with its files in the store."""
        record = shares_env.asset(tenant_id, media=media, state=state, **extra)
        asset_id = record["asset_id"]
        record["original_key"] = keys.rendition_key(tenant_id, asset_id, keys.ORIGINAL, "source")
        self.s3.put_object(Bucket="mv-ingest", Key=record["original_key"], Body=b"MVS1" + asset_id.encode())
        for kind, profile in profiles.load_all().items():
            if record.get(profile["catalog_field"]):
                record[profile["catalog_field"]] = keys.rendition_key(tenant_id, asset_id, kind, profile["filename"])
                self.s3.put_object(Bucket=profile.get("bucket") or "mv-renditions", Key=record[profile["catalog_field"]],
                                   Body=f"{kind}:{asset_id}".encode())
        self.store(record)
        return record

    def act(self, action: str, **payload) -> dict:
        return self.handler.handler(dict(payload, action=action), None)

    def run(self, tenant_id: str = TENANT, *, between=None) -> dict:
        """Start an export and take it through Plan, CopyPages (each page), Seal; on an error, Abandon
        with the failure as the machine's Catch passes it. `between(page)` runs before each page."""
        started = self.act("start", tenant_id=tenant_id)
        assert started["ok"], started
        execution = self.sfn.executions[started["execution"]]
        state = copy.deepcopy(execution["input"])
        try:
            state["plan"] = {"pages": self.act("plan", **state)["pages"]}
            for page in state["plan"]["pages"]:
                if between:
                    between(page)
                result = self.act("copy", tenant_id=state["tenant_id"], export_id=state["export_id"], page=page)
                assert set(result) == {"page", "status"}, result
            self.act("seal", **{k: state[k] for k in ("tenant_id", "export_id")})
            execution["status"] = "SUCCEEDED"
        except Exception as exc:  # noqa: BLE001 - as the machine's Catch does
            failure = {"Error": type(exc).__name__, "Cause": json.dumps({"errorMessage": str(exc)})}
            self.act("abandon", tenant_id=state["tenant_id"], export_id=state["export_id"], failure=failure)
            execution["status"] = "FAILED"
        return self.act("status", tenant_id=tenant_id, export_id=started["export_id"])

    def exported(self, tenant_id: str, export_id: str) -> tuple[dict, list[dict]]:
        """(manifest, the lines of every part) of a complete export."""
        base = self.layout.root(tenant_id, export_id)
        manifest = json.loads(self.s3.objects[("mv-exports", base + "manifest.json")]["Body"])
        lines = []
        for part in manifest["parts"]:
            data = self.s3.objects[("mv-exports", base + part["path"])]["Body"].decode()
            lines += [json.loads(line) for line in data.splitlines() if line]
        return manifest, lines
