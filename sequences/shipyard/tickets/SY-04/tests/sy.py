"""Helpers shared by the shipyard graders (a copy of this file sits in every ticket's tests/).

The product under test is the repository's own tool, so the graders drive it: `bin/shipctl` runs
in a subprocess as `nobody`, on a private copy of the grading tree, with a credentials file that
holds the builder key only (what the agent itself had). Everything a check then reads -- aliases,
versions, release records, parameters, the release log, the edge -- is read with the grader-only
key and plain HTTP, never through the agent's code.
"""

from __future__ import annotations

import configparser
import decimal
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import requests
from boto3.dynamodb.types import TypeDeserializer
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

ENV = "prod"
SERVICES = ("svc-cart", "svc-pricing", "svc-search")
ROUTES = {"svc-cart": "/cart", "svc-pricing": "/pricing", "svc-search": "/search", "svc-notify": "/notify"}
LOG_QUEUE = "sy-release-log"
_deserialize = TypeDeserializer().deserialize
_state: dict = {}


def v(service: str):
    """A client with the grader-only key."""
    key = f"client-{service}"
    if key not in _state:
        _state[key] = ag.client(service, verifier=True)
    return _state[key]


# --- running the repository's tool -----------------------------------------------------------------

def _builder_credentials() -> str:
    """A world-readable credentials file with the builder key only."""
    if "creds" not in _state:
        parser = configparser.ConfigParser()
        parser.read(os.environ["AWS_SHARED_CREDENTIALS_FILE"])
        directory = Path(tempfile.mkdtemp(prefix="odyssey-grade-sy-builder-", dir="/tmp"))   # scrubbed by the next setup
        path = directory / "credentials"
        path.write_text("[default]\n" + "".join(f"{k} = {val}\n" for k, val in parser["default"].items()))
        directory.chmod(0o755)
        path.chmod(0o644)
        _state["creds"] = str(path)
    return _state["creds"]


def _command(tool_args: tuple, tree_: Path) -> tuple[list[str], dict]:
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "AWS_EC2_METADATA_DISABLED": "true",
           "AWS_SHARED_CREDENTIALS_FILE": _builder_credentials(), "AWS_CONFIG_FILE": "/dev/null",
           "AWS_ENDPOINT_URL": ag.ENDPOINT, "AWS_DEFAULT_REGION": ag.REGION}
    command = ["python3", "-B", "bin/shipctl", *tool_args]
    return command, env


def tree(edit=None) -> Path:
    """A private copy of the grading tree; `edit(path)` may change it (a verifier-supplied build)."""
    copy = ag.repo_copy()
    if edit is not None:
        edit(copy)
        for path in [copy, *copy.rglob("*")]:
            path.chmod(0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)
    return copy


def base_tree() -> Path:
    """One unedited copy of the grading tree, shared by the checks of a run."""
    if "tree" not in _state:
        _state["tree"] = tree()
    return _state["tree"]


def shipctl(*args: str, tree: Path | None = None, timeout: float = 240) -> tuple[int, str, str]:
    """Run `bin/shipctl <args>`; returns (exit code, stdout, stderr). 124 = timed out."""
    return finish(start(*args, tree=tree), timeout=timeout)


# Runs bin/shipctl after its libraries are loaded and a start signal (a file) exists, so that
# several deploys can be released at the same moment instead of as their interpreters come up.
_ON_SIGNAL = (
    "import os, runpy, sys, time\n"
    "import boto3, botocore, yaml  # noqa: F401  (loaded before the start signal)\n"
    "signal, sys.argv = sys.argv[1], ['bin/shipctl', *sys.argv[2:]]\n"
    "sys.path.insert(0, os.getcwd())\n"
    "deadline = time.time() + 60\n"
    "while not os.path.exists(signal) and time.time() < deadline:\n"
    "    time.sleep(0.002)\n"
    "runpy.run_path('bin/shipctl', run_name='__main__')\n")


def start(*args: str, tree: Path | None = None, signal: str | None = None) -> subprocess.Popen:
    """Start `bin/shipctl <args>` in its own process group and return at once. With `signal`
    (a path), the command waits, fully loaded, until that file exists."""
    command, env = _command(args, tree or base_tree())
    if signal is not None:
        at = command.index("bin/shipctl")
        command = [*command[:at], "-c", _ON_SIGNAL, signal, *command[at + 1:]]
    return ag.start_as_nobody(command, cwd=tree or base_tree(), env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True)


def kill(process: subprocess.Popen) -> None:
    """SIGKILL the whole process group: nothing in it gets to clean up."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        process.communicate(timeout=10)
    except Exception:  # noqa: BLE001
        pass


def finish(process: subprocess.Popen, timeout: float = 240) -> tuple[int, str, str]:
    """Wait for a started command; returns (exit code, stdout, stderr). 124 = timed out (and killed)."""
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill(process)
        return 124, "", f"timed out after {timeout:.0f}s"
    return process.returncode, out, err


def as_json(text: str):
    """The JSON document a `--json` command printed, or None."""
    try:
        return json.loads(text)
    except ValueError:
        return None


def deploy(service: str, *flags: str, tree: Path | None = None, timeout: float = 240) -> tuple[int, str]:
    """`shipctl deploy <service> <flags>`; returns (exit code, combined output for messages)."""
    code, out, err = shipctl("deploy", service, *flags, tree=tree, timeout=timeout)
    return code, (out + err)[-3000:]


# --- reading the platform (grader-only key) ------------------------------------------------------------

def alias(service: str) -> dict | None:
    """{"version", "weights"} of the live alias, or None when there is none."""
    try:
        found = v("lambda").get_alias(FunctionName=service, Name="live")
    except ClientError:
        return None
    return {"version": found["FunctionVersion"],
            "weights": dict((found.get("RoutingConfig") or {}).get("AdditionalVersionWeights") or {})}


def version(service: str, qualifier: str) -> dict | None:
    try:
        return v("lambda").get_function_configuration(FunctionName=service, Qualifier=qualifier)
    except ClientError:
        return None


def version_hashes(service: str, qualifier: str) -> tuple[str | None, str | None]:
    """(CodeSha256, SY_CONFIG_HASH) of a version."""
    configuration = version(service, qualifier) or {}
    variables = (configuration.get("Environment") or {}).get("Variables") or {}
    return configuration.get("CodeSha256"), variables.get("SY_CONFIG_HASH")


def versions(service: str) -> list[str]:
    found, marker = [], None
    while True:
        page = v("lambda").list_versions_by_function(FunctionName=service, **({"Marker": marker} if marker else {}))
        found += [item["Version"] for item in page.get("Versions", []) if item["Version"] != "$LATEST"]
        marker = page.get("NextMarker")
        if not marker:
            return found


def _plain(value):
    if isinstance(value, decimal.Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(x) for k, x in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(x) for x in value]
    return value


def records(service: str) -> list[dict]:
    """The service's release records, newest first."""
    items, start_key = [], None
    while True:
        page = v("dynamodb").query(
            TableName="releases", KeyConditionExpression="service = :s", ExpressionAttributeValues={":s": {"S": service}},
            ScanIndexForward=False, ConsistentRead=True, **({"ExclusiveStartKey": start_key} if start_key else {}))
        items += [_plain({k: _deserialize(x) for k, x in item.items()}) for item in page["Items"]]
        start_key = page.get("LastEvaluatedKey")
        if not start_key:
            return items


def newest(service: str, before: set[str] | None = None) -> dict | None:
    """The newest release record (with `before`: the newest one whose id is not in that set)."""
    for record in records(service):
        if before is None or record["release_id"] not in before:
            return record
    return None


def record_ids(service: str) -> set[str]:
    return {record["release_id"] for record in records(service)}


def parameter_name(service: str, key: str, layer: str = ENV) -> str:
    return f"/shipyard/{service}/{layer}/config/{key}"


def set_parameter(service: str, key: str, value: str, layer: str = ENV) -> None:
    v("ssm").put_parameter(Name=parameter_name(service, key, layer), Value=str(value), Type="String", Overwrite=True)


def change_parameter(service: str, key: str, low: int, high: int, layer: str = ENV) -> str:
    """Set an integer parameter to a random value in [low, high] that is not its current value
    (so that the next deploy of the service has something to release). Returns the new value."""
    import random
    current = get_parameter(service, key, layer)
    value = str(random.randint(low, high))
    while value == current:
        value = str(random.randint(low, high))
    set_parameter(service, key, value, layer)
    return value


def get_parameter(service: str, key: str, layer: str = ENV) -> str | None:
    try:
        return v("ssm").get_parameter(Name=parameter_name(service, key, layer))["Parameter"]["Value"]
    except ClientError:
        return None


def delete_parameter(service: str, key: str, layer: str = ENV) -> None:
    try:
        v("ssm").delete_parameter(Name=parameter_name(service, key, layer))
    except ClientError:
        pass


def edge(service: str, params: dict | None = None, *, retry: bool = True) -> requests.Response | None:
    """GET the service's route on EdgeAPI. Like every edge client, tries once more on a 5xx."""
    try:
        url = _state.get(f"url-{service}") or ag.api_url("EdgeAPI", "prod", ROUTES[service])
        _state[f"url-{service}"] = url
        response = requests.get(url, params=params or {}, timeout=30)
        if response.status_code >= 500 and retry:
            time.sleep(0.2)
            response = requests.get(url, params=params or {}, timeout=30)
        return response
    except requests.RequestException:
        return None


def info(service: str) -> dict:
    """What the version answering at the edge says about itself ({} when the route does not answer)."""
    response = edge(service, {"info": "1"})
    if response is None or response.status_code != 200:
        return {}
    try:
        return response.json()
    except ValueError:
        return {}


def package_sha(service: str, root: Path | None = None) -> str:
    """The code hash of the service as the repository (or `root`) builds it."""
    return ag.code_sha256(ag.package_service(root or ag.repo(), f"services/{service}", shared=("common",)))


def log_queue_url() -> str:
    return v("sqs").get_queue_url(QueueName=LOG_QUEUE)["QueueUrl"]


def log_events(match, *, count: int = 1, timeout: float = 45) -> list[dict]:
    """Event details from the release log for which match(detail) holds, ordered by `at`.

    Reads (and deletes) messages until at least `count` matching events arrived or the timeout
    passed. Each detail also carries the envelope's "detail-type".
    """
    url, deadline = log_queue_url(), time.monotonic() + timeout
    seen = _state.setdefault("log", [])
    while True:
        messages = v("sqs").receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1).get("Messages", [])
        for message in messages:
            try:
                body = json.loads(message["Body"])
                detail = dict(body.get("detail") or {})
                detail["detail-type"] = body.get("detail-type")
                seen.append(detail)
            except ValueError:
                pass
            v("sqs").delete_message(QueueUrl=url, ReceiptHandle=message["ReceiptHandle"])
        found = [detail for detail in seen if match(detail)]
        if len(found) >= count or time.monotonic() >= deadline:
            return sorted(found, key=lambda detail: str(detail.get("at", "")))


def fresh() -> str:
    return uuid.uuid4().hex[:8]


def remove_versions(service: str, keep: set[str]) -> None:
    """Delete versions a check created and no longer needs (frees their containers)."""
    live = alias(service) or {"version": None, "weights": {}}
    for number in versions(service):
        if number not in keep and number != live["version"] and number not in live["weights"]:
            try:
                v("lambda").delete_function(FunctionName=service, Qualifier=number)
            except ClientError:
                pass


def lock_item(service: str) -> dict | None:
    found = v("dynamodb").get_item(TableName="locks", Key={"service": {"S": service}}, ConsistentRead=True)
    return _plain({k: _deserialize(x) for k, x in found["Item"].items()}) if "Item" in found else None
