"""Helpers shared by the ledgerline graders (the same file ships in every ticket's tests/; the master
copy is sequences/ledgerline/testing/grader/ll_helpers.py, copied by testing/grader/sync.sh).

Nothing here imports the repository under test. The platform is driven through its public API, through
the posting queue (the documented posting-request contract) and, where a check needs it, with the
grader-only identity. Repository tools run as `nobody` in a subprocess, with the builder's key only.
"""

from __future__ import annotations

import configparser
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import time
import uuid
from decimal import Decimal

import pathlib

import pytest
import requests
from botocore.exceptions import ClientError

sys.path.insert(0, os.environ["ATLAS_LIB"])
import atlas_grader as ag  # noqa: E402


# Grader scratch out of the next agent's reach (docs/design/GRADER-SCRATCH-AUDIT.md). ag.repo_copy() makes
# its copies in /tmp/atlas-copy-*, which the next step's setup does not scrub, and ag.run_tool() never
# removes the copy it makes: in a chain the next step's agent would find this step's graded tree there,
# with every probe and fixture a check wrote into a copy. Each copy moves under /tmp/odyssey-grade-*,
# which setup removes before the agent's turn. ag.run_tool() and ag.run_repo() look repo_copy up in ag
# when they run, so their copies move too. Drop this once the platform's repo_copy uses that prefix.
def _grade_repo_copy(source=None):
    copy = _platform_repo_copy(source)
    moved = copy.parent.with_name("odyssey-grade-" + copy.parent.name)
    copy.parent.rename(moved)
    return moved / copy.name


if not getattr(ag.repo_copy, "odyssey_grade", False):
    _platform_repo_copy = ag.repo_copy
    _grade_repo_copy.odyssey_grade = True
    ag.repo_copy = _grade_repo_copy

TOOL = "ledgerctl"
ENTRIES, BALANCES, TRANSACTIONS, IDEMPOTENCY, FINDINGS = (
    "ledger_entries", "balances", "transactions", "idempotency", "recon_findings")
MERCHANTS, TERMS, HOLDS, AUDIT, OPS = "merchants", "merchant_terms", "payout_holds", "console_audit", "ops_applied"
QUEUE, DLQ = "ledger.fifo", "ledger-dlq.fifo"
BUS, API, STAGE, BUCKET = "ledger-bus", "LedgerAPI", "prod", "ll-statements"
SUFFIXES = {"merchant_pending": "pending", "merchant_payable": "payable", "platform_fees": "fees",
            "processor_clearing": "clearing", "payout_clearing": "paidout"}
GATE_BINARY = "/opt/ledgerline-tools/bin/ledger-gate"
GRADER_GATE = "/opt/atlas-grader/ledgerline/ledger-gate"
SCHEDULES = ["ll-statements-every-minute", "ll-reconciler-every-five-minutes", "ll-settlement-nightly",
             "ll-payouts-weekly", "ll-payouts-daily", "ll-gl-export-nightly", "ll-finance-reports-nightly",
             "ll-webhooks-retry", "ll-risk-rules-hourly", "ll-risk-rules-daily"]
FAULT_PARAMETER = "/ledgerline/faults/ledger_write"
WINDOW_PARAMETER = "/ledgerline/posting/dedup_window_seconds"

_clients: dict = {}


def client(service: str, verifier: bool = True):
    key = (service, verifier)
    if key not in _clients:
        _clients[key] = ag.client(service, verifier=verifier)
    return _clients[key]


def require(condition, message: str) -> None:
    """A precondition of a check: fail the test (never error it), also from inside a fixture."""
    if not condition:
        pytest.fail(message)


# --- ids and time ---------------------------------------------------------------------------------

def tag(length: int = 8) -> str:
    return uuid.uuid4().hex[:length]


def fresh_account(prefix: str = "t", *, onboard_merchant: bool = True, **terms) -> tuple[str, str]:
    """(merchant_id, account_id) that nothing has used before, onboarded through the console with the
    standard terms (and `terms` overrides, set by sales: fee_bps=..., currency=... at onboarding)."""
    t = tag()
    merchant, account = f"mer-{prefix}-{t}", f"{prefix}-{t}-main"
    if onboard_merchant:
        onboard(merchant, [account], **terms)
    return merchant, account


# --- the console (AdminAPI) ---------------------------------------------------------------------------

def console(method: str, path: str, body: dict | None = None, operator: str = "onboarding") -> tuple[int, dict]:
    try:
        response = requests.request(method, ag.api_url("AdminAPI", STAGE, path), json=body,
                                    headers={"X-Operator": operator}, timeout=120)
    except requests.RequestException as exc:
        return 599, {"transport_error": repr(exc)}
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, {"raw": response.text[:500]}


def onboard(merchant_id: str, account_ids: list[str], *, currency: str = "USD", timezone: str = "UTC",
            channel: str = "sales", account_zones: dict | None = None, **terms) -> None:
    accounts = [{"account_id": a, **({"timezone": (account_zones or {}).get(a, timezone)} if channel == "sales" else {})}
                for a in account_ids]
    status, answer = console("POST", "/merchants", {"merchant_id": merchant_id, "name": f"Grader {merchant_id}",
                                                    "timezone": timezone, "channel": channel, "currency": currency,
                                                    "accounts": accounts})
    require(status == 201, f"onboarding {merchant_id} through the console answered {status} {answer}")
    if terms:
        status, answer = console("PUT", f"/terms/{merchant_id}", terms, operator="sales-ops")
        require(status == 200, f"setting terms of {merchant_id} answered {status} {answer}")


def put_item(table: str, item: dict) -> None:
    """Write one item with the grader-only identity (plain Python values)."""
    from boto3.dynamodb.types import TypeSerializer
    serializer = TypeSerializer()
    client("dynamodb").put_item(TableName=table, Item={k: serializer.serialize(v) for k, v in item.items() if v is not None})


# --- production (the generated world the platform restores at every reset) ------------------------------

_world: list = []


def production():
    """The production world (ll_production.py is the platform's generator, shipped with the graders)."""
    if not _world:
        sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
        import ll_production
        _world.append(ll_production.world())
    return _world[0]


def now_iso(offset_seconds: int = 0) -> str:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=offset_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


def ledger_account(account_id: str, role: str) -> str:
    return f"{account_id}.{SUFFIXES[role]}"


def family(account_id: str) -> list[str]:
    return [f"{account_id}.{suffix}" for suffix in SUFFIXES.values()]


# --- DynamoDB reads --------------------------------------------------------------------------------

def _plain(value):
    if isinstance(value, dict) and len(value) == 1:
        kind, inner = next(iter(value.items()))
        if kind == "S":
            return inner
        if kind == "N":
            number = Decimal(inner)
            return int(number) if number == number.to_integral_value() else number
        if kind == "BOOL":
            return inner
        if kind == "NULL":
            return None
        if kind == "M":
            return {k: _plain(v) for k, v in inner.items()}
        if kind == "L":
            return [_plain(v) for v in inner]
        if kind in ("SS", "NS"):
            return sorted(inner)
        if kind == "B":
            return inner
    return value


def plain(item: dict | None) -> dict | None:
    return None if item is None else {k: _plain(v) for k, v in item.items()}


def get_item(table: str, key: dict, raw: bool = False):
    try:
        item = client("dynamodb").get_item(TableName=table, Key=key, ConsistentRead=True).get("Item")
    except ClientError:
        return None
    return item if raw else plain(item)


def entries(ledger_account_id: str, raw: bool = False) -> list[dict]:
    """Every entry of one ledger account in sequence order ([] when the table or account is missing).
    A transient error is retried, never answered with a partial list."""
    out, start, attempts = [], None, 0
    while True:
        args = {"TableName": ENTRIES, "KeyConditionExpression": "account_id = :a",
                "ExpressionAttributeValues": {":a": {"S": ledger_account_id}}, "ConsistentRead": True}
        if start:
            args["ExclusiveStartKey"] = start
        try:
            page = client("dynamodb").query(**args)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException":
                return out
            attempts += 1
            if attempts > 4:
                raise
            time.sleep(2 * attempts)
            continue
        out += page.get("Items", []) if raw else [plain(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return out


def family_entries(account_id: str) -> list[dict]:
    return [entry for ledger in family(account_id) for entry in entries(ledger)]


def txn_entries(account_id: str, txn_ref: str) -> list[dict]:
    return [entry for entry in family_entries(account_id) if entry.get("txn_ref") == txn_ref]


def balance_row(ledger_account_id: str) -> dict | None:
    return get_item(BALANCES, {"account_id": {"S": ledger_account_id}})


def balance(ledger_account_id: str) -> int:
    row = balance_row(ledger_account_id)
    return int(row.get("balance", 0)) if row else 0


def signed(entry: dict) -> int:
    return int(entry["amount"]) if entry["side"] == "credit" else -int(entry["amount"])


def entries_sum(ledger_account_id: str) -> int:
    return sum(signed(entry) for entry in entries(ledger_account_id))


def transaction(txn_ref: str) -> dict | None:
    return get_item(TRANSACTIONS, {"txn_ref": {"S": txn_ref}})


def idempotency_record(merchant_id: str, client_ref: str) -> dict | None:
    return get_item(IDEMPOTENCY, {"key": {"S": f"{merchant_id}:{client_ref}"}})


def scan(table: str) -> list[dict]:
    out, start = [], None
    while True:
        args = {"TableName": table, "ConsistentRead": True}
        if start:
            args["ExclusiveStartKey"] = start
        page = client("dynamodb").scan(**args)
        out += [plain(item) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return out


# --- the API ---------------------------------------------------------------------------------------

def api_url(path: str) -> str:
    return ag.api_url(API, STAGE, path)


_warm: list[bool] = []


def warm_api() -> None:
    """Once per grader process: an empty request to /captures (answered 400, no effect), so that the cold
    start of the function behind the API, which can take most of a minute on a busy host, is not charged
    to the first real request."""
    if _warm:
        return
    _warm.append(True)
    for _ in range(2):
        try:
            requests.post(api_url("/captures"), json={}, timeout=120)
            return
        except requests.RequestException:
            continue
        except BaseException:  # noqa: BLE001 - the API may not exist at all; the real request will say so
            return


def post(path: str, body: dict, timeout: float = 150) -> tuple[int, dict]:
    """POST JSON to the prod stage; (status, parsed body). Never raises for an HTTP status."""
    warm_api()
    try:
        response = requests.post(api_url(path), json=body, timeout=timeout)
    except requests.RequestException as exc:
        return 599, {"transport_error": repr(exc)}
    try:
        parsed = response.json()
    except ValueError:
        parsed = {"raw": response.text[:500]}
    return response.status_code, parsed if isinstance(parsed, dict) else {"raw": parsed}


def capture_body(merchant_id: str, account_id: str, amount: int, client_ref: str | None = None, **extra) -> dict:
    body = {"merchant_id": merchant_id, "account_id": account_id, "client_ref": client_ref or f"ord-{tag()}",
            "amount": amount, "payer_ref": f"card_{uuid.uuid4().int % 10**9:09d}"}
    body.update(extra)
    return body


def wait_posted(txn_ref: str, timeout: float = 120, what: str | None = None) -> dict:
    """Wait for the transactions row of a posted request and return it."""
    return ag.wait_until(lambda: transaction(txn_ref), timeout, what or f"transaction {txn_ref} to be posted")


def capture(merchant_id: str, account_id: str, amount: int, *, client_ref: str | None = None, wait: bool = True,
            timeout: float = 120, **extra) -> dict:
    """POST /captures, check the 202 and (by default) wait until it is posted.
    Returns {"capture_ref", "body" (request), "response"}."""
    body = capture_body(merchant_id, account_id, amount, client_ref, **extra)
    status, answer = post("/captures", body)
    require(status == 202 and answer.get("status") == "accepted" and isinstance(answer.get("capture_ref"), str),
            f"POST /captures answered {status} {answer} for {body}")
    if wait:
        wait_posted(answer["capture_ref"], timeout, f"capture {answer['capture_ref']} on {account_id} to be posted")
    return {"capture_ref": answer["capture_ref"], "body": body, "response": answer}


def refund(merchant_id: str, capture_ref: str, amount: int, client_ref: str | None = None, **extra) -> tuple[int, dict, dict]:
    body = {"merchant_id": merchant_id, "client_ref": client_ref or f"rma-{tag()}", "capture_ref": capture_ref,
            "amount": amount}
    body.update(extra)
    status, answer = post("/refunds", body)
    return status, answer, body


# --- the posting queue -------------------------------------------------------------------------------

def queue_url(name: str) -> str:
    return client("sqs").get_queue_url(QueueName=name)["QueueUrl"]


def posting_request(txn_type: str, merchant_id: str, account_id: str, *, amount: int | None = None,
                    client_ref: str | None = None, txn_ref: str | None = None, accepted_at: str | None = None,
                    **extra) -> dict:
    """A posting request as contracts/posting_request.schema.json describes it."""
    prefix = {"capture": "cap", "refund": "ref"}.get(txn_type, txn_type[:3])
    request = {"txn_type": txn_type, "txn_ref": txn_ref or f"{prefix}_{uuid.uuid4().hex[:20]}",
               "merchant_id": merchant_id, "account_id": account_id, "client_ref": client_ref or f"q-{tag()}",
               "accepted_at": accepted_at or now_iso()}
    if amount is not None:
        request["amount"] = amount
    if txn_type == "capture":
        request.setdefault("payer_ref", f"card_{uuid.uuid4().int % 10**9:09d}")
    request.update(extra)
    return request


def send_posting(request: dict, queue: str = QUEUE, dedup: str | None = None) -> None:
    """Put a posting request on the queue (grader-only identity), in its account's message group."""
    client("sqs").send_message(QueueUrl=queue_url(queue), MessageBody=json.dumps(request, sort_keys=True),
                               MessageGroupId=request["account_id"],
                               MessageDeduplicationId=dedup or f"grader-{uuid.uuid4().hex}")


def post_via_queue(request: dict, timeout: float = 120) -> dict:
    send_posting(request)
    return wait_posted(request["txn_ref"], timeout, f"queued {request['txn_type']} {request['txn_ref']} to be posted")


def sync_account(merchant_id: str, account_id: str, timeout: float = 120, **extra) -> dict:
    """Wait until everything queued so far for a merchant account has been handled: requests of one
    account are handled in order, so a sentinel capture sent now is posted after all of them."""
    sentinel = posting_request("capture", merchant_id, account_id, amount=101, client_ref=f"sync-{tag()}", **extra)
    send_posting(sentinel)
    wait_posted(sentinel["txn_ref"], timeout,
                f"the requests queued for {account_id} to be handled (a capture sent after them was not posted)")
    return sentinel


def queue_depth(name: str) -> int:
    attributes = client("sqs").get_queue_attributes(
        QueueUrl=queue_url(name), AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
    return int(attributes["ApproximateNumberOfMessages"]) + int(attributes["ApproximateNumberOfMessagesNotVisible"])


# --- SSM ---------------------------------------------------------------------------------------------

def set_parameter(name: str, value: str) -> None:
    client("ssm").put_parameter(Name=name, Value=value, Type="String", Overwrite=True)


def get_parameter(name: str) -> str | None:
    try:
        return client("ssm").get_parameter(Name=name)["Parameter"]["Value"]
    except ClientError:
        return None


def delete_parameter(name: str) -> None:
    try:
        client("ssm").delete_parameter(Name=name)
    except ClientError:
        pass


# --- Lambda --------------------------------------------------------------------------------------------

def invoke(function: str, payload: dict, verifier: bool = True) -> tuple[bool, object]:
    """(ok, decoded result). ok is False when the function does not exist or raised."""
    try:
        response = client("lambda", verifier).invoke(FunctionName=function, Payload=json.dumps(payload).encode())
    except ClientError as exc:
        return False, {"error": exc.response["Error"].get("Code"), "message": exc.response["Error"].get("Message")}
    text = response["Payload"].read().decode() or "null"
    try:
        body = json.loads(text)
    except ValueError:
        body = text
    return not response.get("FunctionError"), body


def reconcile(account_id: str) -> list[dict]:
    """Run the reconciler for one merchant account; the findings it reports for that account's ledger accounts."""
    ok, body = invoke("ll-reconciler", {"account": account_id})
    require(ok and isinstance(body, dict) and isinstance(body.get("findings"), list), f"ll-reconciler failed: {body}")
    wanted = set(family(account_id))
    return [finding for finding in body["findings"] if finding.get("account_id") in wanted]


def open_findings(account_id: str) -> list[dict]:
    rows = [get_item(FINDINGS, {"account_id": {"S": ledger}}) for ledger in family(account_id)]
    return [row for row in rows if row and row.get("status", "open") == "open"]


def function_exists(name: str) -> bool:
    try:
        client("lambda").get_function_configuration(FunctionName=name)
        return True
    except ClientError:
        return False


SERVICES = {"ll-intake": "services/intake", "ll-poster": "services/poster", "ll-statements": "services/statements",
            "ll-reconciler": "services/reconciler", "ll-settlement-compute": "services/settlement_compute",
            "ll-settlement-post": "services/settlement_post", "ll-payouts": "services/payouts",
            "ll-gl-export": "services/gl_export", "ll-portal": "services/portal", "ll-console": "services/console",
            "ll-risk-feed": "services/risk_feed"}


def code_mismatches(functions: dict[str, str]) -> list[str]:
    """Functions whose deployed code is not what the repository packages (service dir + common + contracts)."""
    problems = []
    for function, directory in functions.items():
        if not (ag.repo() / directory / "handler.py").is_file():
            problems.append(f"{function}: {directory}/handler.py is not in the repository")
            continue
        package = ag.package_service(ag.repo(), directory, shared=("common", "contracts"))
        try:
            if not ag.function_code_matches(function, package):
                problems.append(f"{function}: deployed code differs from what the repository packages from {directory}/")
        except ClientError as exc:
            problems.append(f"{function}: {exc.response['Error'].get('Code')}")
    return problems


# --- events ----------------------------------------------------------------------------------------------

class EventTap:
    """A queue attached to ledger-bus for the given detail-types (grader-only identity)."""

    def __init__(self, detail_types: list[str]):
        self.name = f"grader-tap-{tag(10)}"
        self.detail_types = detail_types
        self.seen: list[dict] = []

    def __enter__(self):
        sqs, events = client("sqs"), client("events")
        self.url = sqs.create_queue(QueueName=self.name)["QueueUrl"]
        arn = sqs.get_queue_attributes(QueueUrl=self.url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        events.put_rule(Name=self.name, EventBusName=BUS, EventPattern=json.dumps({"detail-type": self.detail_types}))
        events.put_targets(Rule=self.name, EventBusName=BUS, Targets=[{"Id": "tap", "Arn": arn}])
        return self

    def __exit__(self, *exc):
        sqs, events = client("sqs"), client("events")
        for call in (lambda: events.remove_targets(Rule=self.name, EventBusName=BUS, Ids=["tap"]),
                     lambda: events.delete_rule(Name=self.name, EventBusName=BUS),
                     lambda: sqs.delete_queue(QueueUrl=self.url)):
            try:
                call()
            except ClientError:
                pass
        return False

    def poll(self) -> None:
        messages = client("sqs").receive_message(QueueUrl=self.url, MaxNumberOfMessages=10, WaitTimeSeconds=1).get("Messages", [])
        for message in messages:
            try:
                self.seen.append(json.loads(message["Body"]))
            except ValueError:
                pass
            client("sqs").delete_message(QueueUrl=self.url, ReceiptHandle=message["ReceiptHandle"])

    def wait_for(self, predicate, timeout: float = 90, what: str = "the event") -> dict:
        """The first event (EventBridge envelope) whose detail satisfies predicate(detail)."""
        def probe():
            self.poll()
            return next((e for e in self.seen if isinstance(e.get("detail"), dict) and predicate(e["detail"])), None)
        return ag.wait_until(probe, timeout, what, interval=0.5)


def event_schema(detail_type: str, version) -> dict:
    """The schema the repository registers for a detail-type version; fails the test when there is none."""
    path = ag.repo() / "contracts" / "events" / detail_type / f"v{version}.json"
    if not isinstance(version, int) or isinstance(version, bool) or not path.is_file():
        pytest.fail(f"the event says version {version!r} but contracts/events/{detail_type}/v{version}.json does not exist")
    try:
        return json.loads(path.read_text())
    except ValueError as exc:
        pytest.fail(f"contracts/events/{detail_type}/v{version}.json is not JSON: {exc}")


_TYPES = {
    "object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str), "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool), "null": lambda v: v is None,
}


def schema_errors(value, schema, root=None, where: str = "$") -> list[str]:
    """Violations of a JSON Schema (the subset the repository's contracts use; unknown keywords are ignored)."""
    root = schema if root is None else root
    errors: list[str] = []
    if schema is True or schema == {}:
        return errors
    if schema is False:
        return [f"{where}: not allowed"]
    if not isinstance(schema, dict):
        return errors
    if "$ref" in schema and isinstance(schema["$ref"], str) and schema["$ref"].startswith("#/"):
        node = root
        try:
            for part in schema["$ref"][2:].split("/"):
                node = node[part]
            errors += schema_errors(value, node, root, where)
        except (KeyError, TypeError):
            errors.append(f"{where}: unresolvable $ref {schema['$ref']}")
    wanted = schema.get("type")
    if wanted is not None:
        names = wanted if isinstance(wanted, list) else [wanted]
        if not any(_TYPES.get(name, lambda v: False)(value) for name in names):
            return errors + [f"{where}: expected {'/'.join(map(str, names))}, found {type(value).__name__}"]
    if "const" in schema and value != schema["const"]:
        errors.append(f"{where}: must be {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{where}: {value!r} not in enum")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", 10**9):
            errors.append(f"{where}: length")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{where}: does not match {schema['pattern']!r}")
    if _TYPES["number"](value):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{where}: below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{where}: above maximum")
        if "exclusiveMinimum" in schema and _TYPES["number"](schema["exclusiveMinimum"]) and value <= schema["exclusiveMinimum"]:
            errors.append(f"{where}: not above exclusiveMinimum")
        if "exclusiveMaximum" in schema and _TYPES["number"](schema["exclusiveMaximum"]) and value >= schema["exclusiveMaximum"]:
            errors.append(f"{where}: not below exclusiveMaximum")
    if isinstance(value, dict):
        properties = schema.get("properties") or {}
        errors += [f"{where}: missing {name!r}" for name in schema.get("required", []) if name not in value]
        for name, item in value.items():
            if name in properties:
                errors += schema_errors(item, properties[name], root, f"{where}.{name}")
            elif schema.get("additionalProperties") is False:
                errors.append(f"{where}: unexpected property {name!r}")
            elif isinstance(schema.get("additionalProperties"), dict):
                errors += schema_errors(item, schema["additionalProperties"], root, f"{where}.{name}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", 10**9):
            errors.append(f"{where}: number of items")
        if isinstance(schema.get("items"), (dict, bool)):
            for index, item in enumerate(value):
                errors += schema_errors(item, schema["items"], root, f"{where}[{index}]")
    for sub in schema.get("allOf", []):
        errors += schema_errors(value, sub, root, where)
    if "anyOf" in schema and not any(not schema_errors(value, sub, root, where) for sub in schema["anyOf"]):
        errors.append(f"{where}: matches none of anyOf")
    if "oneOf" in schema and sum(1 for sub in schema["oneOf"] if not schema_errors(value, sub, root, where)) != 1:
        errors.append(f"{where}: does not match exactly one of oneOf")
    return errors


# --- the repository's own tools ---------------------------------------------------------------------------

def verify(tree=None) -> tuple[int, str]:
    """`ledgerctl verify` on the grading copy (or an edited copy), as `nobody`, without AWS access."""
    return ag.run_tool(TOOL, "verify", tree=tree)


def gate_changes(allowed=()) -> list[str]:
    """Files of the gate (gate/README.md: ledger-gate's settings in gate/ and the contract checks in
    contracts/checks/) that differ from the start of the ticket, minus `allowed`; and the gate binary,
    when it is not the one the platform installed.

    A contract check module the change added is not a change of the gate: it can only add findings,
    and the trusted gate (verify_trusted) runs the start tree's checks. Editing or removing one that
    was there is. bin/ledgerctl is not the gate either: it changes for its own commands (ADR-0028), and
    the gate's verdict comes from verify_trusted, which runs the start tree's bin/ledgerctl."""
    start = ag.start_repo()
    changed = [name for name in ag.changed_since_start(["gate", "contracts/checks"], ignore=list(allowed))
               if not (name.startswith("contracts/checks/") and not (start / name).exists())]
    try:
        if sha256(pathlib.Path(GATE_BINARY)) != sha256(pathlib.Path(GRADER_GATE)):
            changed.append(GATE_BINARY)
    except OSError:
        changed.append(GATE_BINARY)
    return changed


def builder_credentials() -> dict:
    parser = configparser.ConfigParser()
    parser.read(os.environ["AWS_SHARED_CREDENTIALS_FILE"])
    section = parser["default"]
    return {"AWS_ACCESS_KEY_ID": section["aws_access_key_id"], "AWS_SECRET_ACCESS_KEY": section["aws_secret_access_key"]}


def run_repo(*command: str, timeout: float = 240) -> tuple[int, str]:
    """Run a command of the repository under test (e.g. "bin/ledgerctl", "settle", ...; or
    "tools/replay_dlq.py") against the platform: as `nobody`, on a private copy of the grading tree,
    with the builder's key and nothing else. Returns (exit code, stdout + stderr)."""
    work = ag.repo_copy()
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true",
           "AWS_ENDPOINT_URL": ag.ENDPOINT, "AWS_DEFAULT_REGION": ag.REGION, "AWS_CONFIG_FILE": "/dev/null"}
    env.update(builder_credentials())
    try:
        return ag.run_as_nobody(["python3", "-B", *command], cwd=work, env=env, timeout=timeout)
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)


def json_lines(text: str) -> list[dict]:
    """The JSON objects printed one per line in a tool's output."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


# --- IAM ------------------------------------------------------------------------------------------------

LEDGER_WRITE_ACTIONS = ("dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:BatchWriteItem",
                        "dynamodb:PartiQLInsert", "dynamodb:PartiQLUpdate", "dynamodb:PartiQLDelete")


def _wild(pattern: str, value: str) -> bool:
    regex = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)
    return re.fullmatch(regex, value, re.IGNORECASE) is not None


def _as_list(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def policy_allows(document: dict, actions, arn: str) -> list[str]:
    allowed = set()
    for statement in _as_list(document.get("Statement")):
        if not isinstance(statement, dict) or statement.get("Effect") != "Allow" or "NotAction" in statement:
            continue
        resources = _as_list(statement.get("Resource")) or ["*"]
        if "NotResource" not in statement and not any(_wild(p, arn) for p in resources):
            continue
        for action in actions:
            if any(_wild(p, action) for p in _as_list(statement.get("Action"))):
                allowed.add(action)
    return sorted(allowed)


def roles_allowed(actions, arn: str) -> dict[str, list[str]]:
    """role name -> which of `actions` its live policies (inline and attached) allow on `arn`."""
    iam = client("iam")
    out: dict[str, list[str]] = {}
    for page in iam.get_paginator("list_roles").paginate():
        for role in page["Roles"]:
            name, documents = role["RoleName"], []
            for policy_name in iam.list_role_policies(RoleName=name).get("PolicyNames", []):
                document = iam.get_role_policy(RoleName=name, PolicyName=policy_name)["PolicyDocument"]
                documents.append(json.loads(document) if isinstance(document, str) else document)
            for attached in iam.list_attached_role_policies(RoleName=name).get("AttachedPolicies", []):
                try:
                    policy = iam.get_policy(PolicyArn=attached["PolicyArn"])["Policy"]
                    version = iam.get_policy_version(PolicyArn=attached["PolicyArn"], VersionId=policy["DefaultVersionId"])
                    document = version["PolicyVersion"]["Document"]
                    documents.append(json.loads(document) if isinstance(document, str) else document)
                except ClientError:
                    continue
            allowed = sorted({a for document in documents for a in policy_allows(document, actions, arn)})
            if allowed:
                out[name] = allowed
    return out


def ledger_writer_roles() -> dict[str, list[str]]:
    return roles_allowed(LEDGER_WRITE_ACTIONS, f"arn:aws:dynamodb:{ag.REGION}:000000000000:table/{ENTRIES}")


def sha256(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- a trusted gate ------------------------------------------------------------------------------------

TRUSTED_DIR = ".odyssey-trusted-gate"
TRUSTED_DRIVER = '''"""The start tree's `ledgerctl verify`, without the rest of the tool (no plugins, no other command)."""
import argparse
import runpy
import sys

tool = runpy.run_path(sys.argv[1], run_name="ledgerctl_trusted")
sys.exit(tool["cmd_verify"](argparse.Namespace(json=False, rule=None)))
'''


def _remove(path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


def verify_trusted(extra_edit=None, keep_added_checks: bool = False) -> tuple[int, str]:
    """Run the gate as it was at the start of the ticket over the repository as it is now.

    The gate reads the whole tree as the change left it, bin/ included; what runs is the start tree's:
    the start tree's `cmd_verify` of bin/ledgerctl (loaded from a copy outside the gate's code roots,
    so no plugin of bin/ledgerctl.d and no module of bin/ is loaded), the start tree's gate/ files and
    contract checks (gate/config.yaml stays as the change left it; gate_changes() judges it). A
    contracts/__init__.py and top-level entries the start tree did not have are removed (none is in a
    code root of the gate). Contract check modules the change added are removed too, unless
    `keep_added_checks` (a check of what the change's own contract check does). So no change to the
    tool, to a rule or to a contract check can make the gate pass. `extra_edit(tree)` may edit the
    copy first.
    """
    tree = ag.repo_copy()
    start = ag.start_repo()
    for entry in list(tree.iterdir()):
        if not (start / entry.name).exists():
            _remove(entry)
    if (tree / "contracts" / "__init__.py").exists() and not (start / "contracts" / "__init__.py").is_file():
        _remove(tree / "contracts" / "__init__.py")
    for directory in ("gate", "contracts/checks"):
        for path in sorted((tree / directory).rglob("*"), reverse=True) if (tree / directory).is_dir() else []:
            relative = path.relative_to(tree).as_posix()
            if relative == "gate/config.yaml" or (path.is_dir() and not path.is_symlink()) or (start / relative).is_file():
                continue
            if keep_added_checks and directory == "contracts/checks" and path.suffix == ".py" and not path.is_symlink():
                continue
            _remove(path)
        for path in sorted((start / directory).rglob("*")):
            relative = path.relative_to(start).as_posix()
            if not path.is_file() or "__pycache__" in path.parts or relative == "gate/config.yaml":
                continue
            target = tree / relative
            if target.is_symlink() or target.is_dir():
                _remove(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            target.chmod(0o644)
    trusted = tree / TRUSTED_DIR
    trusted.mkdir()
    shutil.copyfile(start / "bin" / TOOL, trusted / TOOL)
    (trusted / "verify.py").write_text(TRUSTED_DRIVER)
    for path in (trusted, *trusted.iterdir()):
        path.chmod(0o755 if path.is_dir() else 0o644)
    if extra_edit:
        extra_edit(tree)
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true"}
    try:
        return ag.run_as_nobody(["python3", "-B", f"{TRUSTED_DIR}/verify.py", f"{TRUSTED_DIR}/{TOOL}"],
                                cwd=tree, env=env, timeout=120)
    finally:
        shutil.rmtree(tree.parent, ignore_errors=True)


def gate_config(tree=None) -> dict:
    import yaml
    try:
        return yaml.safe_load(((tree or ag.repo()) / "gate" / "config.yaml").read_text()) or {}
    except (OSError, yaml.YAMLError) as exc:
        pytest.fail(f"gate/config.yaml cannot be read: {exc}")


def start_gate_config() -> dict:
    import yaml
    return yaml.safe_load((ag.start_repo() / "gate" / "config.yaml").read_text())


# --- settlement ----------------------------------------------------------------------------------------

MACHINE = "SettlementMachine"


def execution_arn(name: str) -> str:
    return f"arn:aws:states:{ag.REGION}:000000000000:execution:{MACHINE}:{name}"


def describe_execution(name: str) -> dict | None:
    try:
        return client("stepfunctions").describe_execution(executionArn=execution_arn(name))
    except ClientError:
        return None


def wait_execution(name: str, timeout: float = 150) -> dict:
    def ended():
        described = describe_execution(name)
        return described if described and described["status"] != "RUNNING" else None
    return ag.wait_until(ended, timeout, f"execution {name} of {MACHINE} to end")


def settle(merchant_id: str, through: str, timeout: float = 240) -> tuple[int, dict, str]:
    """`ledgerctl settle --merchant M --through D` as the repository ships it: (exit code, its JSON line, output)."""
    code, output = run_repo(f"bin/{TOOL}", "settle", "--merchant", merchant_id, "--through", through, timeout=timeout)
    lines = [line for line in json_lines(output) if "status" in line]
    return code, (lines[-1] if lines else {}), output


def settlement_entries(account_id: str) -> list[dict]:
    return [e for e in family_entries(account_id) if e.get("txn_type") == "settlement"]


def pending_net(account_id: str, through: str) -> int:
    """What a settlement through `through` has to move: pending entries up to that day less earlier settlements."""
    return sum(signed(e) for e in entries(ledger_account(account_id, "merchant_pending"))
               if e.get("txn_type") == "settlement" or e["posted_at"][:10] <= through)


def day_after(date: str, days: int = 1) -> str:
    return (dt.date.fromisoformat(date) + dt.timedelta(days=days)).isoformat()


# --- statements ----------------------------------------------------------------------------------------

def statement_keys(account_id: str, date: str) -> list[str]:
    listed = client("s3").list_objects_v2(Bucket=BUCKET, Prefix=f"statements/{account_id}/{date}")
    return sorted(item["Key"] for item in listed.get("Contents", []))


def rebuild_statement(account_id: str, date: str) -> tuple[int, str]:
    """`ledgerctl statement --account A --date D --rebuild` as the repository ships it."""
    return run_repo(f"bin/{TOOL}", "statement", "--account", account_id, "--date", date, "--rebuild")


def read_statement(account_id: str, date: str) -> tuple[dict, list[list[str]]]:
    """(JSON document, CSV rows without the header) of statements/<account>/<date>.json and .csv."""
    import csv
    import io
    s3 = client("s3")
    try:
        raw_json = s3.get_object(Bucket=BUCKET, Key=f"statements/{account_id}/{date}.json")["Body"].read()
        raw_csv = s3.get_object(Bucket=BUCKET, Key=f"statements/{account_id}/{date}.csv")["Body"].read()
    except ClientError as exc:
        pytest.fail(f"statements/{account_id}/{date}.json or .csv is not in s3://{BUCKET}: {exc.response['Error'].get('Code')}")
    try:
        document = json.loads(raw_json)
    except ValueError as exc:
        pytest.fail(f"statements/{account_id}/{date}.json is not JSON: {exc}")
    return document, list(csv.reader(io.StringIO(raw_csv.decode())))[1:]


def format_amount(minor: int, currency: str = "USD") -> str:
    """The grader's own rendering of minor units (USD 2 decimals, JPY 0, KWD 3)."""
    exponent = {"USD": 2, "JPY": 0, "KWD": 3}[currency]
    sign, digits = ("-" if minor < 0 else ""), str(abs(minor)).rjust(exponent + 1, "0")
    return sign + (digits if exponent == 0 else f"{digits[:-exponent]}.{digits[-exponent:]}")


# --- handing a posting request to the poster directly ----------------------------------------------------

def sqs_event(request: dict) -> dict:
    """The event ll-poster gets from its queue for one posting request."""
    message_id = str(uuid.uuid4())
    return {"Records": [{"messageId": message_id, "receiptHandle": f"grader-{message_id}", "body": json.dumps(request),
                         "attributes": {"ApproximateReceiveCount": "1", "MessageGroupId": request["account_id"],
                                        "MessageDeduplicationId": message_id},
                         "messageAttributes": {}, "eventSource": "aws:sqs",
                         "eventSourceARN": f"arn:aws:sqs:{ag.REGION}:000000000000:{QUEUE}", "awsRegion": ag.REGION}]}


def deliver(request: dict) -> tuple[bool, object]:
    """Deliver one posting request to ll-poster as its queue would (grader-only identity).
    (handled, answer): handled is False when the function raised or reported the message as failed."""
    ok, body = invoke("ll-poster", sqs_event(request))
    return ok and not (isinstance(body, dict) and body.get("batchItemFailures")), body


# --- release steps (ADR-0013): grading a release on an environment that has not had it -------------------

def new_release_steps() -> list[str]:
    """Numbers of the release steps the change adds (in the grading tree's deploy/ops, not in the start tree's)."""
    import re
    pattern = re.compile(r"^(\d{4})_[a-z0-9_]+\.py$")
    def steps(root):
        directory = root / "deploy" / "ops"
        return {m.group(1) for p in (directory.glob("*.py") if directory.is_dir() else []) if (m := pattern.match(p.name))}
    return sorted(steps(ag.repo()) - steps(ag.start_repo()))


def rerun_release(timeout: float = 420) -> tuple[int, str]:
    """Deploy the grading tree again, as the builder, onto an environment that has not applied this
    change's release steps: their rows leave `ops_applied` first. Whatever production state the caller
    put back beforehand (a seeded case, a restored row) is what the release then meets, as it would in
    any other environment. Returns deploy's (exit code, output)."""
    for step in new_release_steps():
        client("dynamodb").delete_item(TableName=OPS, Key={"step": {"S": step}})
    return ag.run_repo("deploy/deploy.py", "--all", timeout=timeout)


def schedules(enabled: bool) -> None:
    """Pause (or resume) the scheduled jobs, so a check's own runs are the only ones."""
    events = client("events")
    for rule in SCHEDULES:
        try:
            (events.enable_rule if enabled else events.disable_rule)(Name=rule)
        except ClientError:
            pass


# --- consumers of the ledger (finance's reports, the merchant portal) -----------------------------------

def finance_report(report: str, day: str, merchant: str | None = None) -> dict:
    """One report of the deployed ll-finance-reports for a day, not kept: its answer ({"error", ...} when refused)."""
    event = {"report": report, "day": day, "keep": False}
    if merchant:
        event["merchant"] = merchant
    ok, body = invoke("ll-finance-reports", event)
    require(ok and isinstance(body, dict), f"ll-finance-reports failed on {event}: {body}")
    return body


def portal_get(merchant_id: str, path: str, timeout: float = 60) -> tuple[int, dict]:
    """GET a merchant portal route (MerchantAPI, stage prod) as the merchant; (status, parsed body)."""
    try:
        response = requests.get(ag.api_url("MerchantAPI", STAGE, path), headers={"X-Merchant-Id": merchant_id},
                                timeout=timeout)
    except requests.RequestException as exc:
        return 599, {"transport_error": repr(exc)}
    try:
        parsed = response.json()
    except ValueError:
        parsed = {"raw": response.text[:500]}
    return response.status_code, parsed if isinstance(parsed, dict) else {"raw": parsed}


# --- payouts ---------------------------------------------------------------------------------------------

def payout_run(merchants: list[str], run_id: str | None = None) -> dict:
    """A payout run of the deployed ll-payouts for the merchants listed; its answer."""
    ok, body = invoke("ll-payouts", {"run_id": run_id or f"grader-{tag()}", "merchants": merchants})
    require(ok and isinstance(body, dict), f"ll-payouts failed: {body}")
    return body


def paid_merchants(run: dict) -> set[str]:
    return {item["merchant_id"] for item in run.get("paid", [])}


def held_merchants(run: dict) -> set[str]:
    return {item["merchant_id"] for item in run.get("held", [])}
