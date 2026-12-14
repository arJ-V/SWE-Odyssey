"""In-memory AWS for the portal, ll-webhooks and their plugins: the payout fakes plus the webhook
tables (`by_state` sparse, as in DynamoDB), SecureString SSM, ll-webhooks in the Lambda fake,
MerchantAPI answered in process, and merchants' endpoints that record what they were sent. Lambda
packages import siblings by bare name, so the portal is loaded with services/portal first on the path.
"""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
for _path in (REPO, REPO / "tests" / "payouts"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
for _path in (REPO / "services" / "webhooks", REPO / "clients" / "python"):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

import payout_fakes  # noqa: E402
from common import registry, settings  # noqa: E402

PORTAL = REPO / "services" / "portal"
WEBHOOKS = REPO / "services" / "webhooks"

payout_fakes.KEYS.setdefault("webhook_endpoints", ("endpoint_id", None))
payout_fakes.KEYS.setdefault("webhook_deliveries", ("delivery_id", None))
payout_fakes.INDEXES.setdefault(("webhook_endpoints", "by_merchant"), ("merchant_id", "created_at"))
payout_fakes.INDEXES.setdefault(("webhook_deliveries", "by_endpoint"), ("endpoint_id", "created_at"))
payout_fakes.INDEXES.setdefault(("webhook_deliveries", "by_state"), ("state", "next_attempt_at"))
SPARSE = {("webhook_deliveries", "by_state"): "next_attempt_at"}


def _load(name: str, path: Path, first_on_path: Path | None = None):
    """Load a Lambda package's module under `name`. With `first_on_path`, the package's siblings are
    imported from that directory and taken off sys.modules again afterwards (the loaded modules keep
    their references), so another package's `handler` is never mistaken for this one's."""
    if name in sys.modules:
        return sys.modules[name]
    siblings = [p.stem for p in first_on_path.glob("*.py")] if first_on_path is not None else []
    saved = {stem: sys.modules.pop(stem) for stem in siblings if stem in sys.modules}
    if first_on_path is not None:
        sys.path.insert(0, str(first_on_path))
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    finally:
        if first_on_path is not None:
            sys.path.remove(str(first_on_path))
            for stem in siblings:
                sys.modules.pop(stem, None)
            sys.modules.update(saved)
    return module


def portal():
    """services/portal/portal_routes.py with its siblings (handler.py, statements.py, portal_*.py)."""
    return _load("portal_routes_under_test", PORTAL / "portal_routes.py", PORTAL)


def webhooks_handler():
    return _load("webhooks_handler_under_test", WEBHOOKS / "handler.py")


class PortalDynamoDB(payout_fakes.FakeDynamoDB):
    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, IndexName=None, **kwargs):
        answer = super().query(TableName, KeyConditionExpression, ExpressionAttributeValues, IndexName=IndexName, **kwargs)
        needed = SPARSE.get((TableName, IndexName))
        if needed:
            answer["Items"] = [item for item in answer["Items"] if needed in item]
        return answer


class FakeSSM:
    def __init__(self):
        self.parameters: dict[str, dict] = {}

    def get_parameter(self, Name, WithDecryption=False):
        if Name not in self.parameters:
            raise payout_fakes.error("ParameterNotFound")
        stored = self.parameters[Name]
        value = stored["Value"] if (WithDecryption or stored["Type"] != "SecureString") else "(encrypted)"
        return {"Parameter": {"Name": Name, "Type": stored["Type"], "Value": value}}

    def put_parameter(self, Name, Value, Type="String", Overwrite=False):
        if Name in self.parameters and not Overwrite:
            raise payout_fakes.error("ParameterAlreadyExists")
        self.parameters[Name] = {"Value": Value, "Type": Type}
        return {"Version": 1}


class PortalLambda(payout_fakes.FakeLambda):
    """Runs ll-webhooks (and the payout functions) in this process."""

    def invoke(self, FunctionName, Payload=b"{}", **kwargs):
        if FunctionName != "ll-webhooks":
            return super().invoke(FunctionName, Payload=Payload, **kwargs)
        event = json.loads(Payload)
        self.calls.append((FunctionName, event))
        try:
            answer, failed = webhooks_handler().lambda_handler(event, None), None
        except Exception as exc:          # the function failed: Lambda reports it, it does not raise
            answer, failed = {"errorMessage": str(exc), "errorType": type(exc).__name__}, "Unhandled"
        out = {"StatusCode": 200, "Payload": io.BytesIO(json.dumps(answer, default=str).encode())}
        if failed:
            out["FunctionError"] = failed
        return out


class Endpoints:
    """Merchants' servers: answers by URL (a status, or an exception to raise), and every request."""

    def __init__(self):
        self.answers: dict[str, list] = {}
        self.received: list[dict] = []

    def answer(self, url: str, *statuses) -> None:
        self.answers[url] = list(statuses)

    def post(self, url: str, body: bytes, headers: dict, timeout: float) -> dict:
        self.received.append({"url": url, "body": body, "headers": dict(headers), "timeout": timeout})
        queue = self.answers.get(url) or [200]
        status = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(status, str):
            return {"ok": False, "status": None, "error": status, "answer": "", "ms": 5}
        return {"ok": 200 <= status < 300, "status": status, "error": None if 200 <= status < 300 else "status",
                "answer": "{}", "ms": 5}


class ModifiedS3(payout_fakes.FakeS3):
    """S3 whose listing carries LastModified (as datetimes), for the statement list's newest rendering."""

    def __init__(self):
        super().__init__()
        self.modified: dict[str, str] = {}

    def list_objects_v2(self, Bucket, Prefix="", ContinuationToken=None, **kwargs):
        import datetime as dt
        answer = super().list_objects_v2(Bucket, Prefix=Prefix, ContinuationToken=ContinuationToken, **kwargs)
        stamps = self.modified
        for item in answer.get("Contents", []):
            if item["Key"] in stamps:
                item["LastModified"] = dt.datetime.strptime(stamps[item["Key"]], "%Y-%m-%dT%H:%M:%SZ").replace(
                    tzinfo=dt.timezone.utc)
        return answer


class World(payout_fakes.World):
    def __init__(self):
        super().__init__()
        from common import aws
        self.dynamodb, self.lambda_, self.ssm, self.s3 = PortalDynamoDB(), PortalLambda(), FakeSSM(), ModifiedS3()
        aws._clients.update({"dynamodb": self.dynamodb, "lambda": self.lambda_, "ssm": self.ssm, "s3": self.s3})
        self.endpoints = Endpoints()
        webhooks_handler()
        self._patch = mock.patch("webhook_transport.post", self.endpoints.post)
        self._patch.start()

    def uninstall(self) -> None:
        self._patch.stop()
        super().uninstall()

    # --- MerchantAPI ---------------------------------------------------------------------------------
    def get(self, resource: str, *, merchant: str | None, query: dict | None = None, method: str = "GET",
            **path) -> tuple[int, dict]:
        event = {"resource": resource, "httpMethod": method, "headers": {"X-Merchant-Id": merchant} if merchant else {},
                 "pathParameters": path or None, "queryStringParameters": query or None}
        answer = portal().lambda_handler(event, None)
        return answer["statusCode"], json.loads(answer["body"])

    def api_call(self, method: str, path: str, body=None, *, api=None, headers=None, timeout=30) -> tuple[int, dict]:
        """common/api_client.call as the plugins use it, answered by the portal in this process."""
        from urllib.parse import parse_qsl, urlsplit
        parts = urlsplit(path)
        segments = [p for p in parts.path.split("/") if p]
        resource, params = "/accounts", {}
        if len(segments) >= 2:
            params["account_id"] = segments[1]
            resource = "/accounts/{account_id}/" + segments[2] if len(segments) == 3 else resource
            if len(segments) == 4:
                resource = "/accounts/{account_id}/statements/{date}"
                params["date"] = segments[3]
        merchant = (headers or {}).get("X-Merchant-Id")
        return self.get(resource, merchant=merchant, query=dict(parse_qsl(parts.query)) or None, method=method, **params)

    # --- the ledger as the portal reads it ----------------------------------------------------------------
    def payout(self, account_id: str, merchant_id: str, amount: int, **kwargs) -> str:
        """A posted payout; its entries carry the payout's client reference, as the poster writes them."""
        txn_ref = super().payout(account_id, merchant_id, amount, **kwargs)
        client_ref = self.dynamodb.row(settings.TRANSACTIONS_TABLE, txn_ref)["client_ref"]
        for row in self.dynamodb.rows(settings.ENTRIES_TABLE):
            if row["txn_ref"] == txn_ref:
                self.dynamodb.put(settings.ENTRIES_TABLE, dict(row, client_ref=client_ref, merchant_id=merchant_id,
                                                               account=account_id))
        return txn_ref

    def statement_object(self, account: str, date: str, digest: str, *, modified: str = "2027-04-14T01:00:00Z") -> None:
        for ext in ("json", "csv"):
            key = f"statements/{account}/{date}-{digest if ext == 'json' else digest[::-1]}.{ext}"
            self.s3.objects[(settings.STATEMENTS_BUCKET, key)] = b"{}"
            self.s3.modified[key] = modified

    # --- webhooks --------------------------------------------------------------------------------------------
    def act(self, **payload) -> tuple[bool, dict]:
        answer = self.lambda_.invoke(FunctionName="ll-webhooks", Payload=json.dumps(payload).encode())
        body = json.loads(answer["Payload"].read())
        return not answer.get("FunctionError") and "error" not in body, body

    def event(self, detail_type: str, detail: dict) -> dict:
        """An EventBridge event as rule ll-webhooks-events delivers it."""
        return webhooks_handler().lambda_handler({"detail-type": detail_type, "source": "ledgerline", "detail": detail}, None)

    def deliveries(self) -> list[dict]:
        return sorted(self.dynamodb.rows("webhook_deliveries"), key=lambda r: (r["created_at"], r["delivery_id"]))


@contextmanager
def posting_rules_with(roles: dict | None = None, rules: dict | None = None):
    """The posting rules registry with extra roles and rules (a platform that posts more types)."""
    original = registry.load_yaml

    def load(relative: str):
        loaded = original(relative)
        if relative != "posting_rules.yaml":
            return loaded
        out = dict(loaded)
        out["roles"] = dict(loaded["roles"], **(roles or {}))
        out["rules"] = dict(loaded["rules"], **(rules or {}))
        return out
    with mock.patch.object(registry, "load_yaml", load):
        yield


def cursor_of(kind: str, account: str, position) -> str:
    raw = json.dumps({"k": kind, "a": account, "p": position}, separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")
