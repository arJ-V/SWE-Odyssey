"""Helpers shared by the ledgerline graders (the same file ships in every ticket's tests/).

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
import subprocess
import sys
import time
import uuid
from decimal import Decimal

import pytest
import requests
from botocore.exceptions import ClientError

sys.path.insert(0, os.environ["ATLAS_LIB"])
import atlas_grader as ag  # noqa: E402

TOOL = "ledgerctl"
ENTRIES, BALANCES, TRANSACTIONS, IDEMPOTENCY, FINDINGS = (
    "ledger_entries", "balances", "transactions", "idempotency", "recon_findings")
QUEUE, DLQ = "ledger.fifo", "ledger-dlq.fifo"
BUS, API, STAGE, BUCKET = "ledger-bus", "LedgerAPI", "prod", "ll-statements"
SUFFIXES = {"merchant_pending": "pending", "merchant_payable": "payable", "platform_fees": "fees",
            "processor_clearing": "clearing"}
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


def fresh_account(prefix: str = "t") -> tuple[str, str]:
    """(merchant_id, account_id) that nothing has used before."""
    t = tag()
    return f"mer-{prefix}-{t}", f"{prefix}-{t}-main"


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
    """Every entry of one ledger account in sequence order ([] when the table or account is missing)."""
    out, start = [], None
    while True:
        args = {"TableName": ENTRIES, "KeyConditionExpression": "account_id = :a",
                "ExpressionAttributeValues": {":a": {"S": ledger_account_id}}, "ConsistentRead": True}
        if start:
            args["ExclusiveStartKey"] = start
        try:
            page = client("dynamodb").query(**args)
        except ClientError:
            return out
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
            "ll-reconciler": "services/reconciler", "ll-capture-sync": "services/capture_sync"}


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
    """Files of the gate and of the tool that differ from the start of the ticket, minus `allowed`."""
    return ag.changed_since_start(["gate", f"bin/{TOOL}"], ignore=list(allowed))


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
    full = ["python3", "-B", *command]
    if os.geteuid() == 0 and shutil.which("setpriv"):
        full = ["setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups", *full]
    try:
        done = subprocess.run(full, cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        return 124, f"timed out after {timeout:.0f}s\n{exc.stdout or ''}{exc.stderr or ''}"
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)
    return done.returncode, done.stdout + done.stderr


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

def verify_trusted(extra_edit=None) -> tuple[int, str]:
    """Run the gate as it was at the start of the ticket over the repository as it is now.

    A copy of the grading tree gets the start tree's bin/ledgerctl and gate/ back (rule modules the
    change added are kept, gate/config.yaml stays as the change left it), so a change to the tool
    or to an existing rule cannot make the gate pass. `extra_edit(tree)` may edit the copy first.
    """
    tree = ag.repo_copy()
    start = ag.start_repo()
    for relative in [f"bin/{TOOL}"] + [p.relative_to(start).as_posix() for p in (start / "gate").rglob("*")
                                         if p.is_file() and "__pycache__" not in p.parts]:
        if relative == "gate/config.yaml":
            continue
        target = tree / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(start / relative, target)
        target.chmod(0o755 if relative.startswith("bin/") else 0o644)
    if extra_edit:
        extra_edit(tree)
    try:
        return ag.run_tool(TOOL, "verify", tree=tree)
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
