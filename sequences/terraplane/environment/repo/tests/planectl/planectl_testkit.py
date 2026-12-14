"""The pieces planectl's tests share: the fixture repository, fake state objects and a fake account.

The tests never call AWS and never run OpenTofu. A command that reads the account gets `FakeAccount`
through planectl.commands.common.client, and state objects from a dict through common.read_state; the
repository is a copy of tests/planectl/fixtures/repo in a temporary directory, so a test may change it.

Run them from the repository root with `pytest tests/planectl` (`-p no:cacheprovider` keeps pytest's
cache out of the tree). planectl's static parts parse HCL with python-hcl2, which is installed for the
interpreter that runs bin/planectl (`python3` on PATH); when pytest runs from another Python
environment without it, this file makes that interpreter's packages importable as well.
"""

from __future__ import annotations

import datetime
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
ACCOUNT = "000000000000"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _borrow_planectl_packages() -> None:
    try:
        import hcl2  # noqa: F401
        return
    except ImportError:
        pass
    python = shutil.which("python3")
    if not python:
        return
    done = subprocess.run([python, "-c", "import json, sys; print(json.dumps(sys.path))"], capture_output=True, text=True)
    if done.returncode != 0:
        return
    for entry in json.loads(done.stdout or "[]"):
        if entry and entry.endswith("site-packages") and entry not in sys.path:
            sys.path.append(entry)


_borrow_planectl_packages()


# --- the repository ---------------------------------------------------------------------------------

def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text())


class Args:
    """The parsed arguments a command's run() receives, without argparse."""

    def __init__(self, **values):
        self.__dict__.update(values)


# --- state objects ----------------------------------------------------------------------------------

class States:
    """State objects by key, as common.read_state returns them; records what was read."""

    def __init__(self, docs: dict[str, dict] | None = None):
        self.docs = dict(docs or {})
        self.read: list[str] = []

    def __call__(self, key: str):
        self.read.append(key)
        return self.docs.get(key)


def resource(rtype: str, name: str, attrs: dict | list[dict], module: str | None = None, index=None) -> dict:
    """One `resources` entry of a state document."""
    instances = attrs if isinstance(attrs, list) else [attrs]
    entry = {"mode": "managed", "type": rtype, "name": name, "provider": 'provider["registry.opentofu.org/hashicorp/aws"]',
             "instances": [({"index_key": index} if index is not None else {}) | {"attributes": a} for a in instances]}
    if module:
        entry["module"] = module
    return entry


def state_doc(*resources: dict) -> dict:
    return {"version": 4, "terraform_version": "1.8.5", "serial": 3, "lineage": "test", "outputs": {},
            "resources": list(resources)}


# --- the account ------------------------------------------------------------------------------------

def client_error(code: str, operation: str = "Call"):
    from botocore.exceptions import ClientError
    return ClientError({"Error": {"Code": code, "Message": code}}, operation)


def _epoch(text: str) -> float:
    return datetime.datetime.fromisoformat(text).replace(tzinfo=datetime.timezone.utc).timestamp()


class FakeAccount:
    """An account in memory with the calls planectl's report commands make. Lists are paged two items
    at a time, so every caller has to follow the paging tokens."""

    PAGE = 2

    def __init__(self):
        self.queues: dict[tuple[str, str], dict] = {}
        self.tables: dict[tuple[str, str], dict] = {}
        self.topics: dict[tuple[str, str], dict] = {}
        self.subscriptions: list[dict] = []
        self.parameters: dict[tuple[str, str], dict] = {}
        self.keys: dict[tuple[str, str], dict] = {}
        self.aliases: dict[tuple[str, str], str] = {}
        self.buckets: dict[str, dict] = {}
        self.roles: dict[str, dict] = {}
        self.refuse: set[tuple[str, str]] = set()      # (service, operation) that answer AccessDenied
        self.calls: list[tuple[str, str, str]] = []

    # building the world
    def queue(self, name, region="us-east-1", created="2026-11-02T10:00:00", tags=None):
        self.queues[(region, name)] = {"created": _epoch(created), "tags": dict(tags or {})}
        return self

    def table(self, name, region="us-east-1", created="2026-11-02T10:00:00", tags=None):
        self.tables[(region, name)] = {"created": datetime.datetime.fromisoformat(created).replace(
            tzinfo=datetime.timezone.utc), "tags": dict(tags or {})}
        return self

    def topic(self, name, region="us-east-1", tags=None):
        self.topics[(region, name)] = {"tags": dict(tags or {})}
        return self

    def subscription(self, topic, endpoint, sub_id, region="us-east-1"):
        arn = f"arn:aws:sns:{region}:{ACCOUNT}:{topic}:{sub_id}"
        self.subscriptions.append({"region": region, "SubscriptionArn": arn, "Protocol": "sqs", "Endpoint": endpoint,
                                   "TopicArn": f"arn:aws:sns:{region}:{ACCOUNT}:{topic}"})
        return arn

    def parameter(self, name, region="us-east-1", tags=None):
        self.parameters[(region, name)] = {"tags": dict(tags or {})}
        return self

    def key(self, key_id, region="us-east-1", state="Enabled", tags=None, rotation=True, manager="CUSTOMER"):
        self.keys[(region, key_id)] = {"state": state, "tags": dict(tags or {}), "rotation": rotation, "manager": manager}
        return self

    def alias(self, name, key_id, region="us-east-1"):
        self.aliases[(region, name)] = key_id
        return self

    def bucket(self, name, region="us-east-1", created="2026-11-02T10:00:00", tags=None, encryption=("AES256", None)):
        self.buckets[name] = {"region": region, "created": datetime.datetime.fromisoformat(created).replace(
            tzinfo=datetime.timezone.utc), "tags": dict(tags or {}), "encryption": encryption}
        return self

    def role(self, name, policies=(), tags=None):
        self.roles[name] = {"policies": list(policies), "tags": dict(tags or {})}
        return self

    # the client factory common.client is replaced with
    def client(self, service: str, region: str = "us-east-1"):
        return _FakeClient(self, service, region)


def _page(items: list, token, size: int) -> tuple[list, str | None]:
    start = int(token or 0)
    chunk = items[start:start + size]
    following = start + size
    return chunk, (str(following) if following < len(items) else None)


class _FakeClient:
    def __init__(self, account: FakeAccount, service: str, region: str):
        self.account, self.service, self.region = account, service, region

    def __getattr__(self, operation):
        handler = getattr(self, f"_{self.service}_{operation}", None)
        if handler is None:
            raise AttributeError(f"the fake account has no {self.service}.{operation}")

        def call(**kwargs):
            self.account.calls.append((self.service, operation, self.region))
            if (self.service, operation) in self.account.refuse:
                raise client_error("AccessDenied", operation)
            return handler(**kwargs)
        return call

    def _arn(self, kind: str, name: str) -> str:
        return f"arn:aws:{kind}:{self.region}:{ACCOUNT}:{name}"

    # sqs
    def _sqs_list_queues(self, MaxResults=1000, NextToken=None, QueueNamePrefix=""):
        urls = [f"http://sqs.{r}.localhost:4566/{ACCOUNT}/{n}" for (r, n) in sorted(self.account.queues)
                if r == self.region and n.startswith(QueueNamePrefix)]
        chunk, token = _page(urls, NextToken, FakeAccount.PAGE)
        return {"QueueUrls": chunk} | ({"NextToken": token} if token else {})

    def _queue(self, url):
        name = url.rsplit("/", 1)[-1]
        if (self.region, name) not in self.account.queues:
            raise client_error("AWS.SimpleQueueService.NonExistentQueue")
        return self.account.queues[(self.region, name)]

    def _sqs_get_queue_url(self, QueueName):
        self._queue(QueueName)
        return {"QueueUrl": f"http://sqs.{self.region}.localhost:4566/{ACCOUNT}/{QueueName}"}

    def _sqs_get_queue_attributes(self, QueueUrl, AttributeNames):
        return {"Attributes": {"CreatedTimestamp": str(int(self._queue(QueueUrl)["created"]))}}

    def _sqs_list_queue_tags(self, QueueUrl):
        return {"Tags": self._queue(QueueUrl)["tags"]}

    # dynamodb
    def _dynamodb_list_tables(self, ExclusiveStartTableName=None):
        names = [n for (r, n) in sorted(self.account.tables) if r == self.region]
        start = names.index(ExclusiveStartTableName) + 1 if ExclusiveStartTableName else 0
        chunk = names[start:start + FakeAccount.PAGE]
        more = start + FakeAccount.PAGE < len(names)
        return {"TableNames": chunk} | ({"LastEvaluatedTableName": chunk[-1]} if more else {})

    def _dynamodb_describe_table(self, TableName):
        table = self.account.tables[(self.region, TableName)]
        return {"Table": {"TableName": TableName, "TableArn": self._arn("dynamodb", f"table/{TableName}"),
                          "CreationDateTime": table["created"]}}

    def _dynamodb_list_tags_of_resource(self, ResourceArn):
        name = ResourceArn.rsplit("/", 1)[-1]
        return {"Tags": [{"Key": k, "Value": v} for k, v in self.account.tables[(self.region, name)]["tags"].items()]}

    # sns
    def _sns_list_topics(self, NextToken=None):
        arns = [{"TopicArn": self._arn("sns", n)} for (r, n) in sorted(self.account.topics) if r == self.region]
        chunk, token = _page(arns, NextToken, FakeAccount.PAGE)
        return {"Topics": chunk} | ({"NextToken": token} if token else {})

    def _sns_list_subscriptions(self, NextToken=None):
        subs = [{k: v for k, v in s.items() if k != "region"} for s in self.account.subscriptions if s["region"] == self.region]
        chunk, token = _page(subs, NextToken, FakeAccount.PAGE)
        return {"Subscriptions": chunk} | ({"NextToken": token} if token else {})

    def _sns_list_tags_for_resource(self, ResourceArn):
        tags = self.account.topics[(self.region, ResourceArn.rsplit(":", 1)[-1])]["tags"]
        return {"Tags": [{"Key": k, "Value": v} for k, v in tags.items()]}

    # ssm
    def _ssm_describe_parameters(self, NextToken=None):
        params = [{"Name": n, "Type": "String", "ARN": self._arn("ssm", "parameter" + n)}
                  for (r, n) in sorted(self.account.parameters) if r == self.region]
        chunk, token = _page(params, NextToken, FakeAccount.PAGE)
        return {"Parameters": chunk} | ({"NextToken": token} if token else {})

    def _ssm_list_tags_for_resource(self, ResourceType, ResourceId):
        tags = self.account.parameters[(self.region, ResourceId)]["tags"]
        return {"TagList": [{"Key": k, "Value": v} for k, v in tags.items()]}

    # kms
    def _kms_list_keys(self, Marker=None):
        keys = [{"KeyId": k, "KeyArn": self._arn("kms", f"key/{k}")} for (r, k) in sorted(self.account.keys) if r == self.region]
        chunk, token = _page(keys, Marker, FakeAccount.PAGE)
        return {"Keys": chunk, "Truncated": token is not None} | ({"NextMarker": token} if token else {})

    def _kms_describe_key(self, KeyId):
        key = self.account.keys[(self.region, KeyId)]
        meta = {"KeyId": KeyId, "Arn": self._arn("kms", f"key/{KeyId}"), "KeyState": key["state"],
                "KeyManager": key["manager"], "KeyUsage": "ENCRYPT_DECRYPT", "MultiRegion": False,
                "CreationDate": datetime.datetime(2026, 10, 1, tzinfo=datetime.timezone.utc)}
        if key["state"] == "PendingDeletion":
            meta["DeletionDate"] = datetime.datetime(2026, 12, 30, tzinfo=datetime.timezone.utc)
        return {"KeyMetadata": meta}

    def _kms_list_aliases(self, Marker=None):
        aliases = [{"AliasName": n, "AliasArn": self._arn("kms", n), "TargetKeyId": k}
                   for (r, n), k in sorted(self.account.aliases.items()) if r == self.region]
        chunk, token = _page(aliases, Marker, FakeAccount.PAGE)
        return {"Aliases": chunk, "Truncated": token is not None} | ({"NextMarker": token} if token else {})

    def _kms_list_resource_tags(self, KeyId):
        tags = self.account.keys[(self.region, KeyId)]["tags"]
        return {"Tags": [{"TagKey": k, "TagValue": v} for k, v in tags.items()]}

    def _kms_get_key_rotation_status(self, KeyId):
        return {"KeyRotationEnabled": self.account.keys[(self.region, KeyId)]["rotation"]}

    # s3
    def _s3_list_buckets(self):
        return {"Buckets": [{"Name": n, "CreationDate": b["created"]} for n, b in sorted(self.account.buckets.items())]}

    def _s3_get_bucket_location(self, Bucket):
        region = self.account.buckets[Bucket]["region"]
        return {"LocationConstraint": None if region == "us-east-1" else region}

    def _s3_get_bucket_tagging(self, Bucket):
        tags = self.account.buckets[Bucket]["tags"]
        if not tags:
            raise client_error("NoSuchTagSet")
        return {"TagSet": [{"Key": k, "Value": v} for k, v in tags.items()]}

    def _s3_get_bucket_encryption(self, Bucket):
        if Bucket not in self.account.buckets:
            raise client_error("NoSuchBucket")
        encryption = self.account.buckets[Bucket]["encryption"]
        if encryption is None:
            raise client_error("ServerSideEncryptionConfigurationNotFoundError")
        algorithm, key = encryption
        default = {"SSEAlgorithm": algorithm} | ({"KMSMasterKeyID": key} if key else {})
        return {"ServerSideEncryptionConfiguration": {"Rules": [{"ApplyServerSideEncryptionByDefault": default}]}}

    # iam
    def _iam_list_roles(self, Marker=None):
        roles = [{"RoleName": n, "Arn": f"arn:aws:iam::{ACCOUNT}:role/{n}",
                  "CreateDate": datetime.datetime(2026, 9, 1, tzinfo=datetime.timezone.utc)}
                 for n in sorted(self.account.roles)]
        chunk, token = _page(roles, Marker, FakeAccount.PAGE)
        return {"Roles": chunk, "IsTruncated": token is not None} | ({"Marker": token} if token else {})

    def _iam_list_role_policies(self, RoleName, Marker=None):
        names = self.account.roles[RoleName]["policies"]
        chunk, token = _page(names, Marker, FakeAccount.PAGE)
        return {"PolicyNames": chunk, "IsTruncated": token is not None} | ({"Marker": token} if token else {})

    def _iam_list_role_tags(self, RoleName):
        return {"Tags": [{"Key": k, "Value": v} for k, v in self.account.roles[RoleName]["tags"].items()]}
