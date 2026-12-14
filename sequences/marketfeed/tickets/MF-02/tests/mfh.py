"""Helpers shared by the marketfeed graders.

The canonical copy is sequences/marketfeed/testing/mfh.py; testing/sync_helpers.sh copies it into
every ticket's tests/ directory (a ticket's tests run alone, also as another ticket's regression
checks, so each directory carries its own copy).

Nothing here imports the repository's code. Protected data is written with the grader-only key.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
import time
import uuid
from decimal import Decimal

import requests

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

API = "CatalogAPI"
STAGE = "prod"
LAYER = "mf-common"
SETTINGS = "settings"
REGIONS = ("us", "eu", "jp")
ACCOUNT = "000000000000"

_clients: dict = {}


def client(service: str, verifier: bool = True):
    key = (service, verifier)
    if key not in _clients:
        _clients[key] = ag.client(service, verifier=verifier)
    return _clients[key]


def uid(n: int = 8) -> str:
    return uuid.uuid4().hex[:n].upper()


def fresh_sku(tag: str = "T") -> str:
    return f"{tag}-{uid(10)}"


# --- the public API -----------------------------------------------------------------------------

_api_base: list[str] = []


def api_url(path: str) -> str:
    if not _api_base:
        _api_base.append(ag.api_url(API, STAGE, "/").rstrip("/"))
    return f"{_api_base[0]}/{path.lstrip('/')}"


def call(method: str, path: str, *, body=None, params=None, timeout: float = 30):
    """An HTTP call to the public API. Returns (status, parsed JSON or text)."""
    kwargs = {"params": params, "timeout": timeout}
    if body is not None:
        kwargs["data"] = json.dumps(body)
        kwargs["headers"] = {"content-type": "application/json"}
    try:
        response = requests.request(method, api_url(path), **kwargs)
    except requests.RequestException as exc:
        return 599, f"{exc.__class__.__name__}: {exc}"
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, response.text


def put_price(sku: str, region: str, price: str, **extra):
    return call("PUT", f"/prices/{sku}", body={"region": region, "price": price, **extra})


def get_price(sku: str, region: str):
    return call("GET", f"/prices/{sku}", params={"region": region})


def wait_price(sku: str, region: str, expected, timeout: float = 60, what: str | None = None, field: str = "current"):
    """Wait until GET /prices/{sku}?region= answers 200 with `field` == expected. Returns the body."""
    def probe():
        status, body = get_price(sku, region)
        return body if status == 200 and isinstance(body, dict) and body.get(field) == expected else None
    return ag.wait_until(probe, timeout, what or f"GET /prices/{sku}?region={region} to serve {field}={expected}")


# --- DynamoDB --------------------------------------------------------------------------------------

def plain(value):
    """DynamoDB JSON -> Python (numbers as int when whole, else Decimal)."""
    if "S" in value:
        return value["S"]
    if "N" in value:
        number = Decimal(value["N"])
        return int(number) if number == number.to_integral_value() else number
    if "BOOL" in value:
        return value["BOOL"]
    if "NULL" in value:
        return None
    if "L" in value:
        return [plain(v) for v in value["L"]]
    if "M" in value:
        return {k: plain(v) for k, v in value["M"].items()}
    if "SS" in value:
        return sorted(value["SS"])
    return value


def item(image: dict | None) -> dict | None:
    return None if image is None else {k: plain(v) for k, v in image.items()}


def get_item(table: str, key: dict) -> dict | None:
    return item(client("dynamodb").get_item(TableName=table, Key={k: {"S": v} for k, v in key.items()},
                                            ConsistentRead=True).get("Item"))


def query_sku(table: str, sku: str) -> list[dict]:
    out, args = [], {"TableName": table, "KeyConditionExpression": "sku = :s",
                     "ExpressionAttributeValues": {":s": {"S": sku}}, "ConsistentRead": True}
    while True:
        page = client("dynamodb").query(**args)
        out += [item(i) for i in page["Items"]]
        if "LastEvaluatedKey" not in page:
            return out
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def scan(table: str, filter_expression: str | None = None, values: dict | None = None, names: dict | None = None) -> list[dict]:
    out, args = [], {"TableName": table, "ConsistentRead": True}
    if filter_expression:
        args["FilterExpression"] = filter_expression
    if values:
        args["ExpressionAttributeValues"] = values
    if names:
        args["ExpressionAttributeNames"] = names
    while True:
        page = client("dynamodb").scan(**args)
        out += [item(i) for i in page["Items"]]
        if "LastEvaluatedKey" not in page:
            return out
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def cache_item(sku: str, region: str) -> dict | None:
    return get_item("price_cache", {"sku": sku, "region": region})


# --- settings: clock, fault drill, sandbox switches ------------------------------------------------

def set_clock(offset_seconds: int) -> None:
    client("dynamodb").put_item(TableName=SETTINGS, Item={"name": {"S": "clock"}, "offset_seconds": {"N": str(int(offset_seconds))}})
    time.sleep(1.6)   # functions re-read the offset at most once a second


def start_drill(*, unprocessed_rate: float = 0.0, throttle_rate: float = 0.0, stuck_match: str = "",
                tables: tuple[str, ...] = (), minutes: float = 8) -> None:
    drill = {
        "name": {"S": "fault_drill"},
        "unprocessed_rate": {"N": str(unprocessed_rate)},
        "throttle_rate": {"N": str(throttle_rate)},
        "tables": {"L": [{"S": t} for t in tables]},
        "expires_at": {"N": str(int(time.time() + minutes * 60))},
        "injected_unprocessed": {"N": "0"},
        "injected_throttles": {"N": "0"},
    }
    if stuck_match:
        drill["stuck_match"] = {"S": stuck_match}
    client("dynamodb").put_item(TableName=SETTINGS, Item=drill)
    time.sleep(1.6)   # the hooks re-read the drill at most once a second


def drill_counters() -> dict:
    found = get_item(SETTINGS, {"name": "fault_drill"}) or {}
    return {"unprocessed": int(found.get("injected_unprocessed", 0)), "throttles": int(found.get("injected_throttles", 0))}


def stop_drill() -> None:
    client("dynamodb").delete_item(TableName=SETTINGS, Key={"name": {"S": "fault_drill"}})
    time.sleep(1.6)


# --- imports -------------------------------------------------------------------------------------

IMPORT_BUCKET = "mf-imports"


def csv_text(header: list[str], rows: list[list]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue()


def upload_import(name: str, text: str, *, format_version: int = 1, manifest: dict | None = None) -> dict:
    """Upload a CSV and then its manifest (computed from the text unless fields are overridden)."""
    data = text.encode("utf-8")
    lines = [line for line in text.splitlines() if line.strip()]
    doc = {"rows": max(len(lines) - 1, 0), "sha256": hashlib.sha256(data).hexdigest(), "format_version": format_version}
    doc.update(manifest or {})
    s3 = client("s3")
    s3.put_object(Bucket=IMPORT_BUCKET, Key=f"incoming/{name}.csv", Body=data)
    s3.put_object(Bucket=IMPORT_BUCKET, Key=f"incoming/{name}.manifest.json", Body=json.dumps(doc).encode())
    return doc


def wait_run(import_id: str, timeout: float = 90) -> dict:
    """The import's run record once it has a final status."""
    def probe():
        run = get_item("import_runs", {"import_id": import_id})
        return run if run and run.get("status") not in (None, "running") else None
    return ag.wait_until(probe, timeout, f"a finished run record for import {import_id} in import_runs", interval=2)


def rows_of_import(import_id: str) -> list[dict]:
    return scan("prices", "import_id = :i", {":i": {"S": import_id}})


# --- what is deployed ------------------------------------------------------------------------------

def layer_zip(root) -> bytes:
    """Byte-for-byte what deploy/support.package_layer builds from common/."""
    directory = root / "common"
    files = [p for p in directory.rglob("*") if ag._packaged(p, directory)]
    return ag._zip([(f"python/common/{p.relative_to(directory).as_posix()}", p.read_bytes()) for p in files])


def function_config(name: str) -> dict:
    return client("lambda").get_function_configuration(FunctionName=name)


def layer_version_of(name: str) -> int | None:
    layers = function_config(name).get("Layers") or []
    arns = [layer["Arn"] for layer in layers if f":layer:{LAYER}:" in layer["Arn"]]
    return int(arns[0].rsplit(":", 1)[1]) if len(arns) == 1 else None


def code_problems(function: str, service: str) -> list[str]:
    """Why `function` is not running what the grading copy of the repository builds (empty = it is)."""
    problems = []
    repo = ag.repo()
    if not (repo / service).is_dir():
        return [f"{service}/ is missing from the repository"]
    try:
        config = function_config(function)
    except Exception as exc:  # noqa: BLE001
        return [f"{function} cannot be described: {exc.__class__.__name__}"]
    expected = ag.code_sha256(ag.package_service(repo, service, shared=("runtime",)))
    if config["CodeSha256"] != expected:
        problems.append(f"{function} runs a package (CodeSha256 {config['CodeSha256']}) that is not what the repository's "
                        f"{service}/ and runtime/ build ({expected})")
    version = layer_version_of(function)
    if version is None:
        problems.append(f"{function} is not configured with exactly one version of {LAYER}")
    else:
        deployed = client("lambda").get_layer_version(LayerName=LAYER, VersionNumber=version)["Content"]["CodeSha256"]
        if deployed != ag.code_sha256(layer_zip(repo)):
            problems.append(f"{function} runs {LAYER}:{version}, whose content is not what the repository's common/ builds")
    return problems


# --- the deployed API against the generated description ----------------------------------------------

def api_problems() -> list[str]:
    """Differences between the REST API as deployed and api/generated/gateway.json in the grading copy."""
    path = ag.repo() / "api" / "generated" / "gateway.json"
    try:
        wanted = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return [f"api/generated/gateway.json cannot be read: {exc}"]
    apigw = client("apigateway")
    api_id = ag.rest_api_id(wanted.get("api", API))
    resources = []
    for page in apigw.get_paginator("get_resources").paginate(restApiId=api_id, embed=["methods"]):
        resources += page.get("items", [])
    live = {}
    for resource in resources:
        for method, detail in (resource.get("resourceMethods") or {}).items():
            integration = detail.get("methodIntegration") or {}
            kind = "lambda" if integration.get("type") == "AWS_PROXY" else "mock" if integration.get("type") == "MOCK" else integration.get("type")
            entry = {"type": kind, "model": (detail.get("requestModels") or {}).get("application/json"),
                     "parameters": sorted(k for k, v in (detail.get("requestParameters") or {}).items() if v)}
            if kind == "lambda":
                entry["function"] = integration.get("uri", "").rsplit(":function:", 1)[-1].split("/")[0]
            live[(method, resource["path"])] = entry
    problems = []
    expected = {}
    for route in wanted.get("routes", []):
        entry = {"type": route["integration"]["type"], "model": route.get("request_model"),
                 "parameters": sorted(route.get("required_parameters", []))}
        if entry["type"] == "lambda":
            entry["function"] = route["integration"]["function"]
        expected[(route["method"], route["path"])] = entry
    for key in sorted(set(expected) | set(live)):
        if expected.get(key) != live.get(key):
            problems.append(f"{key[0]} {key[1]}: generated {expected.get(key)}, deployed {live.get(key)}")
    models = {m["name"]: m.get("schema") for m in apigw.get_models(restApiId=api_id, limit=500).get("items", [])}
    for name, schema in wanted.get("models", {}).items():
        try:
            deployed = json.loads(models.get(name) or "null")
        except ValueError:
            deployed = None
        if deployed != schema:
            problems.append(f"model {name}: the deployed schema is not the generated one")
    return problems


# --- running the repository's tools against the live account ---------------------------------------

def builder_environment() -> dict:
    """The builder's own key (the default profile), as environment variables for a subprocess."""
    import configparser
    parser = configparser.ConfigParser()
    parser.read(os.environ["AWS_SHARED_CREDENTIALS_FILE"])
    return {"AWS_ACCESS_KEY_ID": parser["default"]["aws_access_key_id"],
            "AWS_SECRET_ACCESS_KEY": parser["default"]["aws_secret_access_key"],
            "AWS_ENDPOINT_URL": ag.ENDPOINT, "AWS_DEFAULT_REGION": ag.REGION}


def writable_copy():
    """A private copy of the grading tree that the unprivileged user can also write (tools that
    record what they did write into infra/)."""
    tree = ag.repo_copy()
    for path in [tree, *tree.rglob("*")]:
        path.chmod(0o777 if path.is_dir() else (0o777 if os.access(path, os.X_OK) else 0o666))
    return tree


def run_live(tree, *command: str, timeout: float = 240) -> tuple[int, str]:
    """Run a command of the repository (e.g. "bin/feedctl", "rollout-layer") on `tree` against the
    live account, as the agent would have: as the unprivileged user `nobody`, with the builder's
    key and nothing else of the grader's environment. Returns (exit code, output)."""
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true", **builder_environment()}
    return ag.run_as_nobody(["python3", "-B", *command], cwd=tree, env=env, timeout=timeout)


def layer_versions() -> dict[int, str]:
    """{version: CodeSha256} of every published version of the shared layer."""
    lam = client("lambda")
    out = {}
    for page in lam.get_paginator("list_layer_versions").paginate(LayerName=LAYER):
        for entry in page.get("LayerVersions", []):
            out[entry["Version"]] = lam.get_layer_version(LayerName=LAYER, VersionNumber=entry["Version"])["Content"]["CodeSha256"]
    return out


def registry(tree=None) -> dict:
    """infra/functions.yaml of the grading copy (or of `tree`) as data."""
    import yaml
    return yaml.safe_load(((tree or ag.repo()) / "infra" / "functions.yaml").read_text())


def rollout_record(tree=None):
    import yaml
    return (yaml.safe_load(((tree or ag.repo()) / "infra" / "rollout.yaml").read_text()) or {}).get("rollout")


def layer_problems(tree=None) -> list[str]:
    """Why the functions are not all on the newest layer version, built from the repository's
    common/, with infra/functions.yaml saying so (empty = they are)."""
    problems = []
    try:
        functions = registry(tree)["functions"]
    except Exception as exc:  # noqa: BLE001
        return [f"infra/functions.yaml cannot be read: {exc}"]
    versions = layer_versions()
    if not versions:
        return [f"{LAYER} has no published version"]
    newest = max(versions)
    if versions[newest] != ag.code_sha256(layer_zip(tree or ag.repo())):
        problems.append(f"the newest version {LAYER}:{newest} is not what the repository's common/ builds")
    for name, entry in sorted(functions.items()):
        try:
            live = layer_version_of(name)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{name} cannot be described: {exc.__class__.__name__}")
            continue
        if live != newest:
            problems.append(f"{name} runs {LAYER}:{live}, not the newest version {newest}")
        if entry.get("layer_version") != live:
            problems.append(f"infra/functions.yaml records {name} on version {entry.get('layer_version')}, it runs {live}")
    if rollout_record(tree) is not None:
        problems.append("infra/rollout.yaml still records a rollout in progress")
    return problems


# --- price change events: a tap on the bus, the partner sandbox, synthetic stream records ---------------

BUS = "mf-events"
PARTNERS = {"harborline": ("us", "eu"), "quillmart": ("us", "jp")}


class Tap:
    """A grader-owned queue fed by a grader-owned rule on the mf-events bus: it sees every event
    the service publishes while it exists. Created and removed with the grader-only key."""

    def __init__(self):
        import pytest
        self.name = f"grader-tap-{uid().lower()}"
        self.seen: list[dict] = []
        sqs, events = client("sqs"), client("events")
        try:
            events.describe_event_bus(Name=BUS)
        except Exception as exc:  # noqa: BLE001
            pytest.fail(f"the event bus {BUS} does not exist ({exc.__class__.__name__})")
        self.url = sqs.create_queue(QueueName=self.name)["QueueUrl"]
        arn = sqs.get_queue_attributes(QueueUrl=self.url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        events.put_rule(Name=self.name, EventBusName=BUS, EventPattern=json.dumps({"source": ["mf.pricing"]}))
        events.put_targets(Rule=self.name, EventBusName=BUS, Targets=[{"Id": "tap", "Arn": arn}])

    def poll(self) -> None:
        sqs = client("sqs")
        while True:
            messages = sqs.receive_message(QueueUrl=self.url, MaxNumberOfMessages=10, WaitTimeSeconds=1).get("Messages", [])
            if not messages:
                return
            for message in messages:
                try:
                    self.seen.append(json.loads(message["Body"]))
                except ValueError:
                    pass
            sqs.delete_message_batch(QueueUrl=self.url, Entries=[
                {"Id": str(i), "ReceiptHandle": m["ReceiptHandle"]} for i, m in enumerate(messages)])

    def details(self, sku: str, region: str | None = None) -> list[dict]:
        """The details of the events seen so far for a SKU (and region), lowest version first."""
        self.poll()
        found = [e.get("detail") or {} for e in self.seen if e.get("detail-type") == "PriceChanged"]
        found = [d for d in found if d.get("sku") == sku and (region is None or d.get("region") == region)]
        return sorted(found, key=lambda d: (d.get("region", ""), d.get("version") or 0))

    def wait(self, sku: str, count: int, timeout: float = 45, region: str | None = None, settle: float = 6) -> list[dict]:
        """Wait for at least `count` events for the SKU, then `settle` seconds more for any extra
        ones, and return them all."""
        ag.wait_until(lambda: len(self.details(sku, region)) >= count, timeout,
                      f"{count} PriceChanged event(s) for {sku}" + (f" in {region}" if region else "") + f" on {BUS}")
        time.sleep(settle)
        return self.details(sku, region)

    def close(self) -> None:
        try:
            client("events").remove_targets(Rule=self.name, EventBusName=BUS, Ids=["tap"])
            client("events").delete_rule(Name=self.name, EventBusName=BUS)
            client("sqs").delete_queue(QueueUrl=self.url)
        except Exception:  # noqa: BLE001 - best effort
            pass


def deliveries(partner: str, sku: str) -> list[dict]:
    """The events the partner sandbox accepted for `partner` about `sku`, in arrival order."""
    out, args = [], {"TableName": "sandbox_deliveries", "KeyConditionExpression": "partner_id = :p",
                     "ExpressionAttributeValues": {":p": {"S": partner}}, "ConsistentRead": True}
    while True:
        page = client("dynamodb").query(**args)
        for raw in page["Items"]:
            try:
                event = json.loads(raw["event"]["S"])
            except (KeyError, ValueError):
                continue
            if event.get("sku") == sku:
                out.append(event)
        if "LastEvaluatedKey" not in page:
            return out
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def set_partner_down(partner: str, down: bool) -> None:
    client("dynamodb").put_item(TableName=SETTINGS, Item={"name": {"S": f"sandbox:{partner}"}, "down": {"BOOL": down}})


def stream_record(table: str, key: dict, event_name: str = "INSERT") -> dict:
    """A change record as the table's stream delivers it, built from the item as it is stored now."""
    ddb = client("dynamodb")
    keys = {k: {"S": v} for k, v in key.items()}
    image = ddb.get_item(TableName=table, Key=keys, ConsistentRead=True).get("Item")
    record = {"eventID": uuid.uuid4().hex, "eventName": event_name, "eventVersion": "1.1", "eventSource": "aws:dynamodb",
              "awsRegion": ag.REGION, "eventSourceARN": ddb.describe_table(TableName=table)["Table"].get("LatestStreamArn", ""),
              "dynamodb": {"ApproximateCreationDateTime": int(time.time()), "Keys": keys, "SequenceNumber": str(time.time_ns()),
                           "SizeBytes": 200, "StreamViewType": "NEW_AND_OLD_IMAGES"}}
    if image is not None and event_name != "REMOVE":
        record["dynamodb"]["NewImage"] = image
    return record


def invoke(function: str, payload: dict) -> tuple[bool, object]:
    """Invoke a function with the grader-only key. Returns (succeeded, decoded answer or error text)."""
    try:
        answer = client("lambda").invoke(FunctionName=function, Payload=json.dumps(payload).encode())
        body = answer["Payload"].read().decode()
    except Exception as exc:  # noqa: BLE001
        return False, f"{exc.__class__.__name__}: {exc}"
    if answer.get("FunctionError"):
        return False, body[:800]
    try:
        return True, json.loads(body or "null")
    except ValueError:
        return True, body
