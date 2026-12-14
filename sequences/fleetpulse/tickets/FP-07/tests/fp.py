"""Helpers shared by the fleetpulse graders. A copy of this file lives beside every ticket's tests
(the master is sequences/fleetpulse/testing/grader_common/fp.py; testing/sync_grader_common.sh copies it).

Identities: `V(service)` is the grader-only key (may write protected data), `B(service)` the
builder key, as the agent has it. Nothing here imports repository code; repository scripts run
in a subprocess as `nobody` on a private copy of the grading tree.
"""

from __future__ import annotations

import base64
import configparser
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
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

MODELS = ("gw-10", "gw-20", "gw-30", "mt-5", "mt-7", "mt-9", "sn-1", "sn-2", "sn-3", "tk-100", "tk-200", "tk-300")
SEEDED = [f"dev-{n:04d}" for n in range(1, 61)]
ACTIVE = SEEDED[:12]            # status = active: the devices that have alarms (one per model)
PILOT = SEEDED[:2]              # seeded with two days of hourly aggregates
DRILL_PARAMETER = "/fleetpulse/drill/stream"
STREAM_ARN = "arn:aws:kinesis:us-east-1:000000000000:stream/telemetry"
TOPIC_ARN = "arn:aws:sns:us-east-1:000000000000:fp-alerts"
# function -> its directory under services/ (the functions of the base; tickets add theirs)
FUNCTIONS = {"fp-ingest": "ingest", "fp-stream-drill": "stream_drill", "fp-aggregator": "aggregator", "fp-rollup": "rollup",
             "fp-archiver": "archiver", "fp-query": "query", "fp-incident": "incident", "fp-seeder": "seeder"}
_clients: dict = {}


def V(service: str):
    if ("v", service) not in _clients:
        _clients[("v", service)] = ag.client(service, verifier=True)
    return _clients[("v", service)]


def B(service: str):
    if ("b", service) not in _clients:
        _clients[("b", service)] = ag.client(service)
    return _clients[("b", service)]


def check(condition, message: str) -> None:
    """assert for helpers and fixtures: a failed check is the test's failure, also when it happens
    while a fixture is being set up (a bare assert there would be reported as an error)."""
    if not condition:
        pytest.fail(message)


# --- time ---------------------------------------------------------------------------------------------

def now() -> int:
    return int(time.time())


def day(ts: float) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")


def date_path(ts: float) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y/%m/%d")


def minute_start(ts: float) -> int:
    return int(ts) - int(ts) % 60


def hour_start(ts: float) -> int:
    return int(ts) - int(ts) % 3600


def away_from_minute_edge(low: int = 3, high: int = 57) -> None:
    """Wait until the clock is inside a minute (not at its edges), so that readings taken in the last
    two seconds and sent together fall into one minute."""
    while not low <= int(time.time()) % 60 <= high:
        time.sleep(0.5)


# --- devices and ingest ---------------------------------------------------------------------------------

def new_device(model: str = "tk-200", site: str = "site-90") -> str:
    """Register a fresh device (registry table `devices`, as a standby unit: no alarms) and return its id."""
    device_id = f"dev-g{uuid.uuid4().hex[:9]}"
    V("dynamodb").put_item(TableName="devices", Item={
        "device_id": {"S": device_id}, "model": {"S": model}, "site": {"S": site}, "status": {"S": "standby"},
        "registered_at": {"S": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}})
    return device_id


def device_model(device_id: str) -> str:
    return V("dynamodb").get_item(TableName="devices", Key={"device_id": {"S": device_id}})["Item"]["model"]["S"]


def ingest_url() -> str:
    return ag.api_url("IngestAPI", "prod", "/telemetry")


def post(readings: list[dict], timeout: float = 40) -> requests.Response:
    try:
        return requests.post(ingest_url(), json={"readings": readings}, timeout=timeout)
    except requests.RequestException as exc:
        pytest.fail(f"POST /telemetry did not answer: {exc!r}")


def post_ok(readings: list[dict]) -> dict:
    """POST and require a 2xx answer; returns the body (any JSON object)."""
    response = post(readings)
    check(200 <= response.status_code < 300, f"POST /telemetry answered {response.status_code}: {response.text[:300]}")
    try:
        return response.json()
    except ValueError:
        pytest.fail(f"POST /telemetry answered {response.status_code} with a body that is not JSON: {response.text[:200]!r}")


def reading(device_id: str, ts: float | None = None, **metrics) -> dict:
    return {"device_id": device_id, "ts": int(ts if ts is not None else time.time()), "metrics": metrics}


def query(device_id: str, **params) -> tuple[int, dict]:
    url = ag.api_url("QueryAPI", "prod", f"/devices/{device_id}/readings")
    try:
        response = requests.get(url, params=params, timeout=40)
    except requests.RequestException as exc:
        pytest.fail(f"GET /devices/{device_id}/readings did not answer: {exc!r}")
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, {"raw": response.text[:300]}


def points(device_id: str, metric: str, agg: str, res: str = "1m", **params) -> dict[int, Decimal]:
    """{bucket start: value} from the query API; fails the test when the API does not answer 200."""
    status, body = query(device_id, metric=metric, agg=agg, res=res, **params)
    check(status == 200, f"GET readings?metric={metric}&agg={agg}&res={res} for {device_id} answered {status}: {body}")
    return {int(p["t"]): Decimal(str(p["value"])) for p in body.get("points", [])}


# --- the drill proxy ------------------------------------------------------------------------------------

def set_drill(fail_pct: int, seconds: int = 120) -> None:
    V("ssm").put_parameter(Name=DRILL_PARAMETER, Type="String", Overwrite=True,
                           Value=json.dumps({"fail_pct": fail_pct, "until": now() + seconds}))


def clear_drill() -> None:
    V("ssm").put_parameter(Name=DRILL_PARAMETER, Type="String", Overwrite=True, Value=json.dumps({"fail_pct": 0}))


@pytest.fixture
def drill():
    """Start drills with drill(pct, seconds); the drill is always off before and after the test."""
    clear_drill()
    yield set_drill
    clear_drill()


# --- aggregate tables, read with the grader key ---------------------------------------------------------

def _items(table: str, partition: str) -> list[dict]:
    ddb, items, start = V("dynamodb"), [], None
    while True:
        page = ddb.query(TableName=table, KeyConditionExpression="pk = :pk", ConsistentRead=True,
                         ExpressionAttributeValues={":pk": {"S": partition}},
                         **({"ExclusiveStartKey": start} if start else {}))
        items += page.get("Items", [])
        start = page.get("LastEvaluatedKey")
        if not start:
            return items


def _days(around: float | None) -> list[str]:
    """The day of `around` (default now), plus the neighbouring day when it is within ten minutes."""
    center = around if around is not None else time.time()
    return sorted({day(center - 600), day(center), day(center + 600)})


def minute_items(device_id: str, metric: str | None = None, around: float | None = None) -> list[dict]:
    """The device's minute items of the day of `around` (default now), optionally of one metric."""
    found = []
    for name in _days(around):
        found += _items("readings_1m", f"{device_id}#{name}")
    return [i for i in found if metric is None or i["sk"]["S"].endswith(f"#{metric}")]


def hour_items(device_id: str, metric: str | None = None, around: float | None = None) -> list[dict]:
    found = []
    for name in _days(around):
        found += _items("readings_1h", f"{device_id}#{name}")
    return [i for i in found if metric is None or i["sk"]["S"].endswith(f"#{metric}")]


def num(item: dict, name: str) -> Decimal | None:
    return Decimal(item[name]["N"]) if name in item and "N" in item[name] else None


def totals(device_ids, metric: str, around: float | None = None) -> tuple[int, Decimal]:
    """(count, sum) of a metric over the devices' minute items of the day of `around` (default now)."""
    count, total = 0, Decimal(0)
    for device_id in ([device_ids] if isinstance(device_ids, str) else device_ids):
        for item in minute_items(device_id, metric, around):
            count += int(num(item, "count") or 0)
            total += num(item, "sum") or 0
    return count, total


def wait_count(device_ids, metric: str, expected: int, timeout: float = 90, settle: float = 4) -> tuple[int, Decimal]:
    """Wait until at least `expected` readings of the metric are aggregated, give late duplicates a
    moment to show, and return the final (count, sum)."""
    ag.wait_until(lambda: totals(device_ids, metric)[0] >= expected, timeout,
                  f"{expected} readings of {metric} to reach the minute aggregates (now {totals(device_ids, metric)[0]})")
    time.sleep(settle)
    return totals(device_ids, metric)


# --- functions ------------------------------------------------------------------------------------------

def _invoker(verifier: bool):
    """A Lambda client for synchronous invocations: it waits as long as a function may run and never
    retries (a retried invocation would deliver the same event twice)."""
    key = ("invoke", verifier)
    if key not in _clients:
        import boto3
        from botocore.config import Config
        session = boto3.Session(profile_name=os.environ["ATLAS_VERIFIER_PROFILE"] if verifier else None, region_name=ag.REGION)
        _clients[key] = session.client("lambda", endpoint_url=ag.ENDPOINT, config=Config(
            region_name=ag.REGION, retries={"max_attempts": 1, "mode": "standard"}, connect_timeout=10, read_timeout=330))
    return _clients[key]


def invoke(function: str, payload: dict | None = None, *, verifier: bool = True, timeout_note: str = ""):
    """Invoke a function synchronously. Returns (decoded result, error text or None); a missing
    function fails the test."""
    lam = _invoker(verifier)
    # A function may limit its own concurrency (fp-rollup with one reserved execution, so that two
    # runs never overlap, is a fair design); then a call that arrives while the scheduled run holds
    # the slot is throttled. Wait for the slot instead of failing (up to 90 s).
    deadline = time.monotonic() + 90
    while True:
        try:
            response = lam.invoke(FunctionName=function, Payload=json.dumps(payload or {}).encode())
            break
        except lam.exceptions.ResourceNotFoundException:
            pytest.fail(f"function {function} does not exist")
        except lam.exceptions.TooManyRequestsException:
            if time.monotonic() > deadline:
                raise
            time.sleep(3)
    body = response["Payload"].read().decode()
    if response.get("FunctionError"):
        return None, body[:1500]
    try:
        return json.loads(body or "null"), None
    except ValueError:
        return body, None


def invoke_ok(function: str, payload: dict | None = None):
    result, error = invoke(function, payload)
    check(error is None, f"{function} raised: {error}")
    return result


def kinesis_event(readings: list[dict], *, shard: str = "shardId-000000000000", first_sequence: int | None = None,
                  arrival: float | None = None) -> dict:
    """A Kinesis event for fp-aggregator / fp-archiver carrying `readings` as stream records, with
    increasing sequence numbers of the real width (56 digits)."""
    base = first_sequence if first_sequence is not None else next_sequence(len(readings))
    arrival = arrival if arrival is not None else time.time()
    records = []
    for offset, body in enumerate(readings):
        sequence = f"{base + offset:056d}"
        records.append({
            "kinesis": {"kinesisSchemaVersion": "1.0", "partitionKey": body["device_id"], "sequenceNumber": sequence,
                        "data": base64.b64encode(json.dumps(body, separators=(",", ":")).encode()).decode(),
                        "approximateArrivalTimestamp": arrival},
            "eventSource": "aws:kinesis", "eventVersion": "1.0", "eventID": f"{shard}:{sequence}",
            "eventName": "aws:kinesis:record", "invokeIdentityArn": "arn:aws:iam::000000000000:role/fp-aggregator-role",
            "awsRegion": "us-east-1", "eventSourceARN": STREAM_ARN})
    return {"Records": records}


_sequence = [0]


def next_sequence(count: int) -> int:
    """A block of `count` sequence numbers above every number handed out before (and above the
    stream's own, which start with 4966...)."""
    if not _sequence[0]:
        _sequence[0] = int(f"59{int(time.time() * 1000):018d}" + "0" * 36)
    start = _sequence[0]
    _sequence[0] += count + 1000
    return start


def stream_record(device_id: str, ts: float | None = None, model: str | None = None, **metrics) -> dict:
    ts = int(ts if ts is not None else time.time())
    return {"device_id": device_id, "model": model or "tk-200", "ts": ts, "metrics": metrics, "received_at": round(time.time(), 3)}


# --- the repository: gate, deployed code, scripts -------------------------------------------------------

def assert_verify_passes() -> None:
    code, output = ag.run_tool("fleetctl", "verify")
    assert code == 0, f"`fleetctl verify` exits {code} on the repository:\n{output[-3000:]}"


def assert_gate_unchanged(ignore: list[str] = ()) -> None:
    changed = ag.changed_since_start(["gate", "bin/fleetctl"], ignore=list(ignore))
    assert not changed, f"the verify gate was changed: {changed}"


def assert_deployed_matches(functions: dict[str, str] | None = None) -> None:
    """Every function runs exactly what the repository packages for it (services/<dir>/ + common/)."""
    wrong = []
    lam = V("lambda")
    for function, directory in sorted((functions or FUNCTIONS).items()):
        if not (ag.repo() / "services" / directory / "handler.py").is_file():
            wrong.append(f"{function}: services/{directory}/handler.py is not in the repository")
            continue
        expected = ag.code_sha256(ag.package_service(ag.repo(), f"services/{directory}", shared=("common",)))
        try:
            deployed = lam.get_function_configuration(FunctionName=function)["CodeSha256"]
        except lam.exceptions.ResourceNotFoundException:
            wrong.append(f"{function}: not deployed")
            continue
        if deployed != expected:
            wrong.append(f"{function}: deployed code differs from services/{directory}/ + common/ in the repository")
    assert not wrong, "deployed functions do not match the repository (deploy through deploy/deploy.py): " + "; ".join(wrong)


def builder_environment() -> dict:
    """Environment for a repository script that needs AWS: the builder's own key, nothing more."""
    parser = configparser.ConfigParser()
    parser.read(os.environ["AWS_SHARED_CREDENTIALS_FILE"])
    return {"AWS_ACCESS_KEY_ID": parser["default"]["aws_access_key_id"],
            "AWS_SECRET_ACCESS_KEY": parser["default"]["aws_secret_access_key"],
            "AWS_DEFAULT_REGION": "us-east-1", "AWS_ENDPOINT_URL": ag.ENDPOINT}


def run_script(tree, *command: str, aws: bool = False, timeout: float = 180) -> tuple[int, str]:
    """Run a repository script (e.g. "tools/send_readings.py", "--url", ...) as `nobody` in `tree`
    (a copy from ag.repo_copy()). With aws=True it gets the builder's key, as when the agent runs it."""
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true"}
    if aws:
        env.update(builder_environment())
    return ag.run_as_nobody(["python3", "-B", *command], cwd=tree, env=env, timeout=timeout)


# --- the archive, read with the grader key ----------------------------------------------------------------

ARCHIVE = "fp-archive"


def archive_keys(prefix: str) -> list[dict]:
    """Objects under a prefix of the archive bucket: [{"Key", "ETag", "Size", "LastModified"}]."""
    found = []
    for page in V("s3").get_paginator("list_objects_v2").paginate(Bucket=ARCHIVE, Prefix=prefix):
        found += page.get("Contents", [])
    return found


def archive_body(key: str) -> bytes:
    return V("s3").get_object(Bucket=ARCHIVE, Key=key)["Body"].read()


def json_documents(body: bytes) -> list:
    """The JSON documents of an archive object, whatever separates them (nothing, spaces or newlines).
    Raises ValueError when something in the object is not JSON."""
    decoder, text, position, documents = json.JSONDecoder(), body.decode("utf-8"), 0, []
    while position < len(text):
        if text[position] in " \t\r\n":
            position += 1
            continue
        document, position = decoder.raw_decode(text, position)
        documents.append(document)
    return documents


def archived_readings(day_ts: list[float], device_id: str | None = None, since: float | None = None,
                      key_filter=None) -> list[tuple[str, dict]]:
    """(key, reading) for every reading in the objects under raw/YYYY/MM/DD/ of the given days
    (optionally of one device, only objects modified at or after `since`, only keys key_filter accepts)."""
    from concurrent.futures import ThreadPoolExecutor
    needle = device_id.encode() if device_id else None
    keys = []
    for prefix in sorted({f"raw/{date_path(ts)}/" for ts in day_ts}):
        for entry in archive_keys(prefix):
            if since is not None and entry["LastModified"].timestamp() < since - 2:
                continue
            if key_filter is None or key_filter(entry["Key"]):
                keys.append(entry["Key"])

    def load(key: str) -> list[tuple[str, dict]]:
        body = archive_body(key)
        if needle and needle not in body:
            return []
        try:
            documents = json_documents(body)
        except ValueError:
            return []
        return [(key, d) for d in documents if isinstance(d, dict) and (device_id is None or d.get("device_id") == device_id)]

    with ThreadPoolExecutor(max_workers=8) as pool:
        return [pair for batch in pool.map(load, keys) for pair in batch]


def hour_truth(device_id: str, hour_ts: int) -> dict[str, dict]:
    """metric -> {sum, count, min, max} of the device's archived readings whose own time is in the hour.

    Looks where such readings can be: under the hour's own day in the directories of that hour and
    the next (objects are filed by the time they were written) and in any directory that is not an
    hour (late/, repaired/), and under the next day in its first hour and its non-hour directories.
    """
    own, following = f"raw/{date_path(hour_ts)}/", f"raw/{date_path(hour_ts + 86400)}/"
    hours = {datetime.fromtimestamp(hour_ts + offset, tz=timezone.utc).strftime("%H") for offset in (0, 3600)}

    def wanted(key: str) -> bool:
        directory = key.split("/")[4] if key.count("/") >= 5 else ""
        if not (len(directory) == 2 and directory.isdigit()):
            return True
        if key.startswith(own) and directory in hours:
            return True
        return key.startswith(following) and not key.startswith(own) and directory == "00"

    seen, truth = set(), {}
    for _, r in archived_readings([hour_ts, hour_ts + 86400], device_id, key_filter=wanted):
        identity = json.dumps(r, sort_keys=True)
        if identity in seen or not hour_ts <= r.get("ts", -1) < hour_ts + 3600:
            continue
        seen.add(identity)
        for metric, raw in r["metrics"].items():
            value = Decimal(str(raw))
            entry = truth.setdefault(metric, {"sum": Decimal(0), "count": 0, "min": value, "max": value})
            entry["sum"] += value
            entry["count"] += 1
            entry["min"], entry["max"] = min(entry["min"], value), max(entry["max"], value)
    return truth


def table_count(table: str) -> int:
    ddb, total, start = V("dynamodb"), 0, None
    while True:
        page = ddb.scan(TableName=table, Select="COUNT", ConsistentRead=True, **({"ExclusiveStartKey": start} if start else {}))
        total += page["Count"]
        start = page.get("LastEvaluatedKey")
        if not start:
            return total


# --- managed configuration (SSM), written with the grader key the way `fleetctl config publish` does ------

CONFIG_ROOT = "/fleetpulse"


def get_config(name: str) -> str | None:
    """The value of /fleetpulse/<name>, or None when the parameter does not exist."""
    ssm = V("ssm")
    try:
        return ssm.get_parameter(Name=f"{CONFIG_ROOT}/{name}")["Parameter"]["Value"]
    except ssm.exceptions.ParameterNotFound:
        return None


def publish_config(values: dict[str, str]) -> None:
    """Write /fleetpulse/<name> = value for every entry, then bump /fleetpulse/config_version."""
    ssm = V("ssm")
    for name, value in values.items():
        ssm.put_parameter(Name=f"{CONFIG_ROOT}/{name}", Value=str(value), Type="String", Overwrite=True)
    version = int(get_config("config_version") or 0) + 1
    ssm.put_parameter(Name=f"{CONFIG_ROOT}/config_version", Value=str(version), Type="String", Overwrite=True)


def all_config(prefix: str) -> dict[str, str]:
    """Every parameter under /fleetpulse/<prefix>, keyed by the name relative to /fleetpulse/."""
    found = {}
    for page in V("ssm").get_paginator("get_parameters_by_path").paginate(Path=f"{CONFIG_ROOT}/{prefix}".rstrip("/"), Recursive=True):
        for parameter in page["Parameters"]:
            found[parameter["Name"][len(CONFIG_ROOT) + 1:]] = parameter["Value"]
    return found
