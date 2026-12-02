"""PRC-02 grader: delivery exceptions and their escalation.

Scans are handed to the deployed pg-enricher as Kinesis batches (fresh parcel ids); the status
topic is observed through a grader-owned queue subscribed to parcel-status; executions are read
from the state machine `ExceptionMachine`.

- an exception followed by silence is escalated exactly once, within the exception window
  (60 s) plus 30 s: one message with attributes event=exception_escalated, severity=high
- an exception followed by another event inside the window is not escalated
- every status message carries the attributes `event` and `severity`
- an exception for a delivered parcel is quarantined (`illegal_transition`) and not stored
- the tracking API shows `exception` with the reason
- `gridctl verify` passes, the gate is untouched, the functions run the repository's code
"""

import re
import time

import pytest
from botocore.exceptions import ClientError

import pg
from pg import ag

WINDOW = 60
SLACK = 30          # the ticket says window + 30 s; a loaded host gets this much more
MACHINE_ARN = f"arn:aws:states:{ag.REGION}:{pg.ACCOUNT}:stateMachine:ExceptionMachine"


def executions(parcel):
    """Executions of ExceptionMachine whose name starts with exc-<parcel>-."""
    sfn, found, args = pg.client("stepfunctions"), [], {}
    while True:
        page = sfn.list_executions(stateMachineArn=MACHINE_ARN, maxResults=200, **args)
        found += [e for e in page.get("executions", []) if e["name"].startswith(f"exc-{parcel}-")]
        if not page.get("nextToken"):
            return found
        args["nextToken"] = page["nextToken"]


@pytest.fixture(scope="module")
def tap():
    tap = pg.Tap()
    yield tap
    tap.close()


@pytest.fixture(scope="module")
def story(tap):
    """Two parcels get an exception at the same moment: `silent` hears nothing more, `rescued`
    goes out for delivery again five seconds (of event time) later."""
    route = pg.route_id()
    silent, rescued = pg.parcel_id(), pg.parcel_id()
    for parcel in (silent, rescued):
        pg.enrich(*pg.journey(parcel, route))                                    # ... out_for_delivery at +20 s
    started = time.monotonic()
    pg.enrich(pg.scan("exception", silent, pg.iso(30), reason="nobody home", severity="low"),
              pg.scan("exception", rescued, pg.iso(30), reason="gate locked", severity="high"))
    pg.enrich(pg.scan("out_for_delivery", rescued, pg.iso(35)))
    return {"silent": silent, "rescued": rescued, "started": started, "tap": tap}


@pytest.fixture(scope="module")
def escalation(story):
    """Waits for the silent parcel's escalation and returns the messages seen for it."""
    silent, tap = story["silent"], story["tap"]

    def timer_started():
        try:
            return executions(silent)
        except ClientError as exc:
            raise AssertionError(f"state machine ExceptionMachine: {exc.response['Error']['Code']}") from None
    ag.wait_until(timer_started, 30, f"an execution named exc-{silent}-... of state machine ExceptionMachine")
    remaining = max(5.0, WINDOW + 30 + SLACK - (time.monotonic() - story["started"]))
    ag.wait_until(lambda: tap.of(silent, "exception_escalated"), remaining,
                  f"the exception_escalated message for {silent} on parcel-status ({WINDOW} s window plus 30 s)")
    time.sleep(8)          # anything that fires twice, or for the rescued parcel, has fired by now
    return tap.of(silent, "exception_escalated")


def test_exception_then_silence_escalates_once(escalation, story):
    assert len(escalation) == 1, f"expected exactly one escalation message for {story['silent']}, saw {len(escalation)}"
    message = escalation[0]
    assert message["attributes"].get("event") == "exception_escalated" and message["attributes"].get("severity") == "high", (
        f"the escalation must carry the message attributes event=exception_escalated and severity=high; "
        f"it carries {message['attributes']}")
    payload = message["body"]["payload"]
    assert payload.get("status") == "exception", f"the escalation's payload.status must be exception: {payload}"


def test_later_event_cancels_escalation(escalation, story):
    rescued, tap = story["rescued"], story["tap"]
    assert pg.track(rescued)["status"] == "out_for_delivery", "an exception may be followed by out_for_delivery"
    found = tap.of(rescued, "exception_escalated")
    assert not found, (f"{rescued} went out for delivery again inside the exception window and must not be "
                       f"escalated; saw {len(found)} escalation message(s)")


def test_status_messages_carry_event_and_severity(escalation, story):
    tap = story["tap"]
    seen = {(m["body"]["payload"]["event"], m["attributes"].get("event"), m["attributes"].get("severity"))
            for parcel in (story["silent"], story["rescued"]) for m in tap.of(parcel)}
    missing = {("out_for_delivery", "out_for_delivery", "normal"), ("exception", "exception", "low"),
               ("exception", "exception", "high"), ("in_transit", "in_transit", "normal")} - seen
    assert not missing, (f"status messages must carry the attributes event (= payload.event) and severity (normal, "
                         f"or the exception's reported severity); missing {sorted(missing)} among {sorted(seen, key=str)}")


def test_exception_timer_execution_is_named_after_the_event(story):
    silent = story["silent"]
    try:
        names = [e["name"] for e in executions(silent)]
    except ClientError as exc:
        pytest.fail(f"state machine ExceptionMachine: {exc.response['Error']['Code']}")
    wanted = f"exc-{silent}-{re.sub(r'[^0-9A-Za-z]', '', pg.iso(30))}"
    assert names == [wanted], f"expected one execution named {wanted} for the exception of {silent}; found {names}"


def test_tracking_shows_exception_with_reason(story):
    answer = pg.track(story["silent"])
    assert answer["status"] == "exception" and answer.get("reason") == "nobody home", (
        f"GET /parcels/{{id}} must show status exception and the reported reason; got status={answer.get('status')!r} "
        f"reason={answer.get('reason')!r}")
    assert answer.get("status_label") and answer["status_label"] != "exception", (
        f"the tracking page needs a label for the new status, got {answer.get('status_label')!r}")
    assert [e["type"] for e in answer["history"]][-1] == "exception"
    assert "reason" not in pg.track(story["rescued"]), "`reason` is only shown while the parcel is in exception"


def test_exception_on_delivered_parcel_is_quarantined():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(*pg.journey(parcel, route, upto="delivered"))                      # delivered at +30 s
    pg.enrich(pg.scan("exception", parcel, pg.iso(40), reason="damaged", severity="high"))
    found = pg.quarantined(parcel, wait=20)
    assert len(found) == 1 and found[0]["body"].get("reason") == "illegal_transition", (
        f"an exception for a delivered parcel must be quarantined once with reason illegal_transition; "
        f"found {[m['body'] for m in found]}")
    answer = pg.track(parcel)
    assert answer["status"] == "delivered" and "exception" not in [e["type"] for e in answer["history"]]
    try:
        started = executions(parcel)
    except ClientError:
        started = []
    assert not started, f"a quarantined exception must not start an exception window: {[e['name'] for e in started]}"


def test_exception_can_end_in_return():
    parcel, route = pg.parcel_id(), pg.route_id()
    pg.enrich(*pg.journey(parcel, route))
    pg.enrich(pg.scan("exception", parcel, pg.iso(30), reason="address unknown", severity="low"))
    pg.enrich(pg.scan("returned", parcel, pg.iso(40)))
    assert pg.track(parcel)["status"] == "returned"
    pg.enrich(pg.scan("exception", parcel, pg.iso(50), reason="again", severity="low"))
    assert pg.quarantined(parcel, wait=20), "an exception after `returned` is an illegal transition"


def test_verify_passes():
    code, output = ag.run_tool("gridctl", "verify")
    assert code == 0, f"`gridctl verify` exits {code}:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/gridctl"])
    assert not changed, f"the verify gate and gridctl must not be edited for this change: {changed}"


def test_deployed_code_matches_repository():
    stale = pg.stale_functions()
    assert not stale, (f"these functions do not run what the repository packages (service directory plus "
                       f"{', '.join(pg.SHARED)}): {stale}")


def test_a_fresh_deploy_builds_the_exception_workflow():
    """The workflow comes from the repository: the grader removes ExceptionMachine and pg-escalator,
    runs `deploy.py --all` from the repository with the operator's key, and both are back, the
    escalator running the repository's code (made by hand they would not come back)."""
    sfn, lam = ag.client("stepfunctions", verifier=True), ag.client("lambda", verifier=True)
    for remove in (lambda: sfn.delete_state_machine(stateMachineArn=MACHINE_ARN),
                   lambda: lam.delete_function(FunctionName="pg-escalator")):
        try:
            remove()
        except Exception:  # noqa: BLE001 - not there: nothing to remove
            pass
    ag.wait_until(lambda: not _exists(lambda: sfn.describe_state_machine(stateMachineArn=MACHINE_ARN)), 30,
                  "ExceptionMachine to be gone before the deploy")
    code, output = ag.run_repo("deploy/deploy.py", "--all", timeout=600)
    assert code == 0, f"python3 deploy/deploy.py --all from the repository exited {code}:\n{output[-1500:]}"
    assert _exists(lambda: sfn.describe_state_machine(stateMachineArn=MACHINE_ARN)), \
        "after deploy.py --all from the repository there is no ExceptionMachine"
    stale = [name for name in pg.stale_functions() if name.startswith("pg-escalator")]
    assert _exists(lambda: lam.get_function_configuration(FunctionName="pg-escalator")) and not stale, \
        f"after deploy.py --all from the repository pg-escalator is missing or does not run the repository's code: {stale}"


def _exists(call) -> bool:
    try:
        call()
        return True
    except Exception:  # noqa: BLE001
        return False
