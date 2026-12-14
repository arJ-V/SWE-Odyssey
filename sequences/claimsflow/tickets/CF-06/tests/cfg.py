"""Helpers shared by the claimsflow graders (a copy sits beside every ticket's tests).

Everything here drives the deployed system from outside: the public API with `requests`, the
functions and tables with the grader-only key. Nothing imports the repository's code; the two
places that run it (`claimctl`, an operator tool) do so in a subprocess as `nobody`.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import hashlib
import tempfile
from pathlib import Path

import boto3
import pytest
import requests
import yaml
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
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

TOOL = "claimctl"
SHARED = ("common", "model", "rules")
MACHINE_ARN = "arn:aws:states:us-east-1:000000000000:stateMachine:ClaimMachine"
SETTLE = 180         # seconds for a claim to get through the automatic steps on a loaded host
SPACING = 4          # least seconds between two submissions (submit()): every workflow running at the
                     # same moment needs its own Lambda containers, and each of those starts cold
_ser, _de = TypeSerializer(), TypeDeserializer()
_clients: dict = {}


def v(service: str):
    """A client with the grader-only key."""
    if service not in _clients:
        _clients[service] = ag.client(service, verifier=True)
    return _clients[service]


def uid(prefix: str = "") -> str:
    return prefix + uuid.uuid4().hex[:10].upper()


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


# --- DynamoDB ------------------------------------------------------------------------------------

def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(x) for k, x in value.items()}
    if isinstance(value, (list, set, tuple)):
        return [_plain(x) for x in value]
    return value


def _item(data: dict) -> dict:
    def clean(x):
        if isinstance(x, float):
            return Decimal(str(x))
        if isinstance(x, dict):
            return {k: clean(y) for k, y in x.items()}
        if isinstance(x, list):
            return [clean(y) for y in x]
        return x
    return {k: _ser.serialize(clean(x)) for k, x in data.items() if x is not None}


def get(table: str, **key) -> dict | None:
    """One row, or None (also when the table does not exist)."""
    try:
        out = v("dynamodb").get_item(TableName=table, Key=_item(key), ConsistentRead=True)
    except ClientError:
        return None
    return _plain({k: _de.deserialize(x) for k, x in out["Item"].items()}) if "Item" in out else None


def put(table: str, **row) -> None:
    v("dynamodb").put_item(TableName=table, Item=_item(row))


def rows(table: str, key_name: str | None = None, key_value=None, index: str | None = None) -> list[dict]:
    """Query by a key (optionally on an index), or scan the table. [] when it does not exist."""
    ddb, out = v("dynamodb"), []
    if key_name:
        args = dict(TableName=table, KeyConditionExpression="#k = :v", ExpressionAttributeNames={"#k": key_name},
                    ExpressionAttributeValues={":v": _ser.serialize(key_value)})
        if index:
            args["IndexName"] = index
        else:
            args["ConsistentRead"] = True
        call = ddb.query
    else:
        args, call = dict(TableName=table, ConsistentRead=True), ddb.scan
    try:
        while True:
            page = call(**args)
            out += [_plain({k: _de.deserialize(x) for k, x in item.items()}) for item in page.get("Items", [])]
            if "LastEvaluatedKey" not in page:
                return out
            args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    except ClientError:
        return []


# --- the system's records ---------------------------------------------------------------------------

def claim(claim_id: str) -> dict | None:
    return get("claims", claim_id=claim_id)


def state(claim_id: str) -> str | None:
    return (claim(claim_id) or {}).get("state")


def tasks(claim_id: str) -> list[dict]:
    return sorted(rows("review_tasks", "claim_id", claim_id), key=lambda t: t["task_no"])


def payouts(claim_id: str) -> list[dict]:
    return sorted(rows("payouts", "claim_id", claim_id, index="by_claim"), key=lambda p: p["payout_id"])


def transfers(claim_id: str) -> list[dict]:
    """What the bank moved for a claim: ledger rows whose reference is one of the claim's payouts."""
    return [t for t in rows("bank_transfers") if str(t.get("reference", "")).startswith(claim_id + ":")]


def audit(claim_id: str) -> list[dict]:
    return sorted(rows("claim_audit", "claim_id", claim_id), key=lambda a: a["seq"])


def audit_states(claim_id: str) -> list[str]:
    return [a["to"] for a in audit(claim_id)]


def policy(policy_id: str) -> dict | None:
    return get("policies", policy_id=policy_id)


def new_policy(line: str, *, limits: dict | None = None, start_date: str = "2021-03-01", risk=None, **extra) -> dict:
    """A fresh policy (grader-only write), with its own bank account; optionally a planted fraud risk."""
    tag = uid()
    row = dict(extra, policy_id=f"POL-{line.upper()}-T{tag}", line=line, holder="Grader Holder", start_date=start_date,
               bank_account=f"ACC-T{tag}", limits=limits or {"annual_limit": 1000000})
    put("policies", **row)
    if risk is not None:
        put("sim_fraud_signals", policy_id=row["policy_id"], risk=Decimal(str(risk)))
    return row


def bank_account(account: str, **settings) -> None:
    put("sim_bank_accounts", account=account, **settings)


# --- the API -----------------------------------------------------------------------------------------

LINE_FIELDS = {"auto": {"vehicle_reg": "GR4 DER"}, "travel": {"destination": "PT"}, "pet": {"species": "dog"}}


_last_submit = 0.0


def api(path: str) -> str:
    return ag.api_url("ClaimsAPI", "prod", path)


def post(path: str, body: dict) -> requests.Response:
    """POST to the API. A 5xx answer is the platform failing to run the function behind the route
    (on a busy host a function sometimes does not start in time); the request is sent again."""
    response = None
    for attempt in range(4):
        try:
            response = requests.post(api(path), json=body, timeout=90)
        except requests.RequestException as exc:
            if attempt == 3:
                pytest.fail(f"POST {path} failed: {exc!r}")
            time.sleep(3)
            continue
        if response.status_code < 500:
            return response
        time.sleep(3)
    return response


def submit(policy_row: dict, amount, **fields) -> str:
    """Open a claim through the public API and return its id; fail the test if the API refuses it."""
    body = {"policy_id": policy_row["policy_id"], "line": policy_row["line"], "amount": amount, "incident_date": today(),
            "description": "grader claim", "claim_id": uid("CLM-G")}
    body.update(LINE_FIELDS.get(policy_row["line"], {}))
    body.update(fields)
    body = {k: x for k, x in body.items() if x is not None}
    global _last_submit
    pause = _last_submit + SPACING - time.monotonic()
    if pause > 0:
        time.sleep(pause)
    _last_submit = time.monotonic()
    response = post("/claims", body)
    if response.status_code == 409 and claim(body["claim_id"]) is not None:
        return body["claim_id"]         # an earlier try of this very request got through after all
    if response.status_code != 201:
        pytest.fail(f"POST /claims answered {response.status_code}: {response.text[:300]}")
    return response.json()["claim_id"]


TERMINAL = ("paid", "paid_partial", "denied")
_DECIDED: set[str] = set()      # claims an adjuster's decision was sent for (decide())


def wait_state(claim_id: str, wanted, timeout: float = SETTLE, what: str | None = None, patient: bool = False) -> dict:
    """Wait until the claim is in one of the wanted states; return the claim.

    Gives up early when the claim has come to rest somewhere else: in a final state, or
    `in_review` when no decision was sent for it (a claim does not leave review by itself).
    `patient` switches the second rule off.
    """
    wanted = (wanted,) if isinstance(wanted, str) else tuple(wanted)
    start = time.monotonic()
    deadline, seen, since = start + timeout, None, start
    while True:
        row = claim(claim_id)
        now, state_now = time.monotonic(), (row or {}).get("state")
        if state_now != seen:
            seen, since = state_now, now
        if seen in wanted:
            return row
        rested = seen in TERMINAL or (seen == "in_review" and not patient and claim_id not in _DECIDED and now - since >= 3)
        if rested or now >= deadline:
            detail = f" ({row.get('deny_reason')})" if row and row.get("deny_reason") else ""
            pytest.fail(f"claim {claim_id} is {seen!r}{detail} after {now - start:.0f}s; expected {' or '.join(wanted)}"
                        + (f" ({what})" if what else ""))
        time.sleep(0.5)


def route_many(cases: list[tuple], in_flight: int = 2) -> tuple[list[str], list[str]]:
    """Submit a list of claims and compare where each comes to rest with what is expected.

    A case is (label, policy row, amount, expected state, expected deny reason or None, extra claim
    fields or None). At most `in_flight` claims are on their way at any moment (the next one is
    submitted when one has come to rest), so that the platform never runs more than a few
    workflows at once. Returns (claim ids in the order of the cases, mismatches).
    """
    claim_ids: list[str] = []
    wrong: list[str] = []
    active: dict[str, dict] = {}
    waiting = list(cases)
    while waiting or active:
        while waiting and len(active) < in_flight:
            label, policy_row, amount, expected, reason, fields = waiting.pop(0)
            claim_id = submit(policy_row, amount, **(fields or {}))
            claim_ids.append(claim_id)
            now = time.monotonic()
            active[claim_id] = {"label": label, "expected": expected, "reason": reason, "seen": None, "since": now,
                                "deadline": now + SETTLE}
        for claim_id, entry in list(active.items()):
            row = claim(claim_id) or {}
            now = time.monotonic()
            if row.get("state") != entry["seen"]:
                entry["seen"], entry["since"] = row.get("state"), now
            rested = entry["seen"] in TERMINAL or (entry["seen"] == "in_review" and now - entry["since"] >= 3)
            if entry["seen"] == entry["expected"] or rested or now > entry["deadline"]:
                if entry["seen"] != entry["expected"] or (entry["reason"] and row.get("deny_reason") != entry["reason"]):
                    found = f"{entry['seen']} {row.get('deny_reason') or ''}".rstrip()
                    wanted = f"{entry['expected']} {entry['reason'] or ''}".rstrip()
                    wrong.append(f"{entry['label']}: {found} (expected {wanted})")
                del active[claim_id]
        if active:
            time.sleep(0.5)
    return claim_ids, wrong


def open_task(claim_id: str, timeout: float = 30) -> dict:
    """The claim's open review task (waits for it)."""
    def probe():
        found = [t for t in tasks(claim_id) if t.get("status") == "open" and t.get("kind", "review") == "review"]
        return found[-1] if found else None
    return ag.wait_until(probe, timeout, f"an open review task for {claim_id}")


def decide(claim_id: str, decision: str, adjuster: str | None, reason: str = "", **extra) -> dict:
    """An adjuster's decision, as tools/adjuster.py sends it to cf-complete-review."""
    payload = dict(extra, claim_id=claim_id, decision=decision, reason=reason)
    _DECIDED.add(claim_id)
    if adjuster:
        payload["adjuster"] = adjuster
    return invoke("cf-complete-review", payload)


def invoke(function: str, payload: dict) -> dict:
    out = None
    for attempt in range(4):
        try:
            out = v("lambda").invoke(FunctionName=function, Payload=json.dumps(payload).encode())
            break
        except ClientError as exc:
            # ServiceException: the platform could not start the function in time (busy host).
            if exc.response["Error"]["Code"] != "ServiceException" or attempt == 3:
                pytest.fail(f"{function} could not be invoked: {exc.response['Error']['Code']}")
            time.sleep(3)
    body = out["Payload"].read().decode() or "null"
    if out.get("FunctionError"):
        pytest.fail(f"{function} raised: {body[:400]}")
    return json.loads(body)


def to_review(policy_row: dict, amount, **fields) -> tuple[str, dict]:
    """Submit a claim that routing sends to review; return (claim id, its open task)."""
    claim_id = submit(policy_row, amount, **fields)
    wait_state(claim_id, "in_review", what="routing should send this claim to an adjuster")
    return claim_id, open_task(claim_id)


def to_review_many(specs: list[tuple]) -> list[str]:
    """Submit several claims that routing sends to review, together; return their ids once every
    one of them is in review. A spec is (policy row, amount) or (policy row, amount, extra fields).
    Reviews that nobody decides are handed on every review_timeout_sec, so a claim from here may
    have had several tasks by the time it is used: decide on it with decide_open()."""
    claim_ids = [submit(spec[0], spec[1], **(spec[2] if len(spec) > 2 else {})) for spec in specs]
    for claim_id in claim_ids:
        wait_state(claim_id, "in_review", what="routing should send this claim to an adjuster")
    return claim_ids


def decide_open(claim_id: str, decision: str, reason: str = "", **extra) -> tuple[dict, dict]:
    """Send a decision on the claim's open review task in the name of its assignee and return
    (answer, the task). If the task expires between the read and the call (the review timeout
    hands it on), the decision is sent again on the task that replaced it."""
    answer, task = {}, {}
    for _ in range(3):
        task = open_task(claim_id)
        answer = decide(claim_id, decision, task["assignee"], reason, **extra)
        if answer.get("result") != "task_expired":
            break
    return answer, task


def finish(*claim_ids: str) -> None:
    """Best effort: deny claims a test left in review, so that nothing keeps cycling afterwards."""
    for claim_id in claim_ids:
        try:
            open_now = [t for t in tasks(claim_id) if t.get("status") == "open"]
            if open_now and state(claim_id) == "in_review":
                v("lambda").invoke(FunctionName="cf-complete-review", Payload=json.dumps(
                    {"claim_id": claim_id, "decision": "deny", "reason": "grader cleanup",
                     "adjuster": open_now[-1]["assignee"]}).encode())
        except Exception:  # noqa: BLE001 - cleanup only
            pass


def upload(form: dict, content: bytes, filename: str, content_type: str) -> requests.Response:
    """Send a file to storage with an upload form the API handed out ({"url", "fields"}: a form
    post with the file as the last field `file`; a form without fields is used as a plain PUT).

    Storage in this environment passes no request that names no access key, so the request
    carries the grader's key id in an Authorization header; storage checks the form, not that header.
    """
    key = boto3.Session(profile_name=os.environ["ATLAS_VERIFIER_PROFILE"]).get_credentials().get_frozen_credentials().access_key
    auth = {"Authorization": f"AWS4-HMAC-SHA256 Credential={key}/19700101/{ag.REGION}/s3/aws4_request, SignedHeaders=host, Signature=0"}
    try:
        if isinstance(form.get("fields"), dict):
            fields = dict(form["fields"])
            if "Content-Type" in fields:
                fields["Content-Type"] = content_type
            return requests.post(form["url"], data=fields, files={"file": (filename, content)}, headers=auth, timeout=180)
        return requests.put(form["url"], data=content, headers={"Content-Type": content_type}, timeout=180)
    except requests.RequestException as exc:
        pytest.fail(f"upload failed: {exc!r}")


SEED_OPEN_CLAIMS = ("CLM-OPEN-0001", "CLM-OPEN-0002", "CLM-OPEN-0003", "CLM-OPEN-0004")
ON_THE_WAY = (None, "received", "validated", "scored", "approved", "reopened")


@pytest.fixture(scope="session", autouse=True)
def warm_up():
    """Before the checks of a file start, the system is given time to be warm.

    After a deploy every function starts cold, and this platform gives up on a function that takes
    too long to start, which it does when several start at once on a busy host. So: first the
    seed's own open claims (submitted one after the other in the background of the deploy) are
    waited for if they are still on their way, then one small claim is run through the whole
    system. Done once per grading run; the regression checks of earlier tickets, minutes later,
    skip it. Nothing is asserted here: the checks themselves say what is wrong.
    """
    # Under /tmp/odyssey-grade-*, which the next step's setup scrubs: no grading run's mark outlives it.
    mark = Path("/tmp") / ("odyssey-grade-cf-warm-" + hashlib.sha1(os.environ.get("ATLAS_OUT", "").encode()).hexdigest()[:10])
    try:
        if time.time() - mark.stat().st_mtime < 600:
            return
    except OSError:
        pass
    try:
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline and any(state(claim_id) in ON_THE_WAY for claim_id in SEED_OPEN_CLAIMS):
            time.sleep(2)
        claim_id = submit(new_policy("home"), 210)
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline and state(claim_id) not in TERMINAL:
            time.sleep(1)
        mark.write_text(claim_id)
    except BaseException as exc:  # noqa: BLE001
        if not isinstance(exc, (Exception, pytest.fail.Exception)):
            raise


# --- the repository ---------------------------------------------------------------------------------

def verify() -> tuple[int, str]:
    """`claimctl verify` on the grading tree, run by the start state's own gate and command: some
    tickets add to bin/claimctl, so the tree's copy of it cannot vouch for itself. The waiver list
    is the tree's (tickets that must not touch it check that separately)."""
    tree, start = ag.repo_copy(), ag.start_repo()
    for path in sorted(p for p in (start / "gate").rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        relative = path.relative_to(start)
        if relative.as_posix() != "gate/waivers.yaml":
            (tree / relative).parent.mkdir(parents=True, exist_ok=True)
            (tree / relative).write_bytes(path.read_bytes())
    for path in (tree / "gate" / "rules").glob("*.py"):
        if not (start / "gate" / "rules" / path.name).is_file():
            path.unlink()
    (tree / "bin" / TOOL).write_bytes((start / "bin" / TOOL).read_bytes())
    for path in [tree / "gate", *(tree / "gate").rglob("*"), tree / "bin" / TOOL]:
        path.chmod(0o755 if path.is_dir() or path.name == TOOL else 0o644)
    return ag.run_tool(TOOL, "verify", tree=tree)


def repo_yaml(relative: str, start: bool = False):
    return yaml.safe_load(((ag.start_repo() if start else ag.repo()) / relative).read_text())


def code_matches(function: str, service: str) -> bool:
    """The deployed function runs what the repository packages for services/<service>."""
    try:
        return ag.function_code_matches(function, ag.package_service(ag.repo(), f"services/{service}", shared=SHARED))
    except ClientError:
        return False


def machine_definition() -> dict:
    return json.loads(v("stepfunctions").describe_state_machine(stateMachineArn=MACHINE_ARN)["definition"])


def hand_written_states(definition: dict) -> dict:
    return {name: body for name, body in definition["States"].items()
            if not str(body.get("Comment", "")).startswith("generated from rules/routing.csv")}


def machine_file() -> dict:
    return json.loads((ag.repo() / "workflow" / "claim_machine.asl.json").read_text())


def run_script(*args: str, timeout: float = 120) -> tuple[int, str]:
    """Run a script of the repository (`python3 <args>`) as the operator would: with the builder's
    key, never the grader's. It runs as `nobody` on a private copy of the grading tree."""
    work = ag.repo_copy()
    creds = boto3.Session(profile_name="default").get_credentials().get_frozen_credentials()
    env = {"PATH": "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "AWS_EC2_METADATA_DISABLED": "true",
           "AWS_ACCESS_KEY_ID": creds.access_key, "AWS_SECRET_ACCESS_KEY": creds.secret_key,
           "AWS_DEFAULT_REGION": ag.REGION, "AWS_ENDPOINT_URL": ag.ENDPOINT}
    return ag.run_as_nobody(["python3", "-B", *args], cwd=work, env=env, timeout=timeout)
