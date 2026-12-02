"""FP-06 grader: alarms see the data, a low battery and a silent device each open exactly one
incident, and incidents close when the alarm recovers.

Two end-to-end flows run at the same time on two active seeded devices (their alarms exist): one device
reports a battery level below its model's threshold until the incident opens and then a healthy
level until it closes; the other reports for a while and then goes silent. Readings go through
the ingest API; incidents are read from the `incidents` table with the grader's key.

The incident handler is also driven directly: alarm notifications shaped like CloudWatch's are
published to fp-alerts with the grader's key (the builder cannot publish there): the same
notification twice, an OK, a second ALARM, and the first ALARM once more.
"""

import copy
import json
import random
import threading
import time
from datetime import datetime, timezone

import pytest

import fp
from fp import ag

FUNCTIONS = dict(fp.FUNCTIONS, **{"fp-recompute": "recompute"})
# The reference adds one rule module to the gate; nobody is required to, but it is not "a changed gate".
NEW_GATE_RULE = "gate/rules/h1_metric_dimensions.py"
_rng = random.Random()
_picked = _rng.sample(fp.ACTIVE[4:], 3)
LOW_DEVICE, SILENT_DEVICE, NOTIFY_DEVICE = _picked


def _incidents(alarm: str) -> list[dict]:
    items = fp.V("dynamodb").query(TableName="incidents", KeyConditionExpression="alarm = :a", ConsistentRead=True,
                                   ExpressionAttributeValues={":a": {"S": alarm}}).get("Items", [])
    return [{name: next(iter(value.values())) for name, value in item.items()} for item in items]


def _stamp(ts: float | None = None) -> str:
    moment = datetime.fromtimestamp(ts if ts is not None else time.time(), tz=timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def _alarm(name: str) -> dict | None:
    found = fp.V("cloudwatch").describe_alarms(AlarmNames=[name])["MetricAlarms"]
    return found[0] if found else None


def _healthy(device: str, battery: float) -> dict:
    return fp.reading(device, battery_pct=battery, rssi=-60, temperature_c=21)


def _wait(probe, timeout: float, interval: float = 2.0, every=None):
    """Poll probe() until truthy or timeout; call every() before each poll. Returns the value or None."""
    deadline = time.monotonic() + timeout
    while True:
        if every:
            every()
        value = probe()
        if value or time.monotonic() >= deadline:
            return value
        time.sleep(interval)


def _low_battery_flow() -> dict:
    alarm_name = f"fp-low-battery-{LOW_DEVICE}"
    alarm = _alarm(alarm_name)
    if alarm is None:
        return {"error": f"alarm {alarm_name} does not exist"}
    low = max(0.0, float(alarm["Threshold"]) - 6)
    before = {i["incident_id"] for i in _incidents(alarm_name)}
    started = _stamp()
    post = lambda value: fp.post([_healthy(LOW_DEVICE, value)])
    fresh = lambda: [i for i in _incidents(alarm_name) if i["incident_id"] not in before]
    opened = _wait(lambda: [i for i in fresh() if i.get("status") == "open"], 70, 3, every=lambda: post(low))
    if not opened:
        return {"error": f"{LOW_DEVICE} reported battery_pct {low} (threshold {alarm['Threshold']}) every 3 s for 70 s and no "
                         f"incident was opened for {alarm_name}; alarm state {(_alarm(alarm_name) or {}).get('StateValue')}"}
    _wait(lambda: False, 14, 3, every=lambda: post(low))            # the condition persists for a while
    during = fresh()
    closed = _wait(lambda: [i for i in fresh() if i.get("status") == "closed" and i.get("closed_at")], 80, 3,
                   every=lambda: post(95))
    return {"started": started, "during": during, "after": fresh(), "closed": bool(closed), "alarm": alarm_name}


def _silent_flow() -> dict:
    alarm_name = f"fp-device-silent-{SILENT_DEVICE}"
    if _alarm(alarm_name) is None:
        return {"error": f"alarm {alarm_name} does not exist"}
    post = lambda: fp.post([_healthy(SILENT_DEVICE, 88)])
    quiet = _wait(lambda: not [i for i in _incidents(alarm_name) if i.get("status") == "open"]
                  and (_alarm(alarm_name) or {}).get("StateValue") == "OK", 75, 3, every=post)
    if not quiet:
        return {"error": f"{SILENT_DEVICE} reported every 3 s for 75 s; {alarm_name} must be OK with no open incident, "
                         f"but its state is {(_alarm(alarm_name) or {}).get('StateValue')} and the open incidents are "
                         f"{[i for i in _incidents(alarm_name) if i.get('status') == 'open']}"}
    before = {i["incident_id"] for i in _incidents(alarm_name)}
    stopped = time.time()
    opened = _wait(lambda: [i for i in _incidents(alarm_name) if i["incident_id"] not in before and i.get("status") == "open"], 130, 3)
    time.sleep(8)
    return {"opened": opened, "after": [i for i in _incidents(alarm_name) if i["incident_id"] not in before],
            "seconds": time.time() - stopped, "alarm": alarm_name}


@pytest.fixture(scope="module")
def flows():
    """Both end-to-end flows, run side by side (two to three minutes)."""
    fp.clear_drill()
    results = {}

    def run(name, flow):
        try:
            results[name] = flow()
        except BaseException as exc:  # noqa: BLE001 - reported by the test that looks at this flow
            results[name] = {"error": f"{type(exc).__name__}: {exc}"}
    threads = [threading.Thread(target=run, args=(name, flow)) for name, flow in
               (("low", _low_battery_flow), ("silent", _silent_flow))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def test_low_battery_opens_exactly_one_incident(flows):
    flow = flows["low"]
    assert "error" not in flow, flow["error"]
    assert len(flow["during"]) == 1 and flow["during"][0].get("status") == "open", (
        f"while the battery stayed low, {flow['alarm']} must have exactly one incident, open: {flow['during']}")
    incident = flow["during"][0]
    assert incident.get("rule") == "low-battery" and incident.get("device_id") == LOW_DEVICE, incident
    assert incident.get("opened_at", "") >= flow["started"][:19], f"opened_at {incident.get('opened_at')} is before the test"


def test_recovery_closes_the_incident(flows):
    flow = flows["low"]
    assert "error" not in flow, flow["error"]
    assert flow["closed"], f"the device reported 95% for 80 s and the incident of {flow['alarm']} was not closed: {flow['after']}"
    assert len(flow["after"]) == 1 and flow["after"][0]["status"] == "closed" and flow["after"][0].get("closed_at"), flow["after"]


def test_silent_device_opens_exactly_one_incident(flows):
    flow = flows["silent"]
    assert "error" not in flow, flow["error"]
    assert flow["opened"], (f"{SILENT_DEVICE} stopped reporting and no device-silent incident was opened within 130 s")
    assert len(flow["after"]) == 1 and flow["after"][0].get("status") == "open", (
        f"a silent device must have exactly one open device-silent incident: {flow['after']}")
    assert flow["after"][0].get("rule") == "device-silent" and flow["after"][0].get("device_id") == SILENT_DEVICE


# --- the incident handler, driven with notifications --------------------------------------------------

def _notification(alarm: dict, state: str, old: str, when: str) -> str:
    return json.dumps({
        "AlarmName": alarm["AlarmName"], "AlarmDescription": alarm.get("AlarmDescription"), "AWSAccountId": "000000000000",
        "AlarmConfigurationUpdatedTimestamp": when, "NewStateValue": state,
        "NewStateReason": "Threshold Crossed" if state == "ALARM" else "Threshold Crossed: recovered",
        "StateChangeTime": when, "Region": "us-east-1", "AlarmArn": alarm["AlarmArn"], "OldStateValue": old,
        "OKActions": alarm.get("OKActions", []), "AlarmActions": alarm.get("AlarmActions", []), "InsufficientDataActions": [],
        "Trigger": {"MetricName": alarm["MetricName"], "Namespace": alarm["Namespace"], "Unit": None,
                    "Period": alarm["Period"], "EvaluationPeriods": alarm["EvaluationPeriods"],
                    "ComparisonOperator": alarm["ComparisonOperator"], "Threshold": alarm["Threshold"],
                    "TreatMissingData": alarm.get("TreatMissingData", ""), "EvaluateLowSampleCountPercentile": "",
                    "Statistic": alarm["Statistic"].upper(), "StatisticType": "Statistic",
                    "Dimensions": [{"value": d["Value"], "name": d["Name"]} for d in alarm["Dimensions"]]}})


def _publish(message: str) -> None:
    fp.V("sns").publish(TopicArn=fp.TOPIC_ARN, Subject="grader", Message=message)


@pytest.fixture(scope="module")
def episode():
    """The alarm of a third device, the incidents it had before, and three state-change times."""
    name = f"fp-low-battery-{NOTIFY_DEVICE}"
    alarm = _alarm(name)
    fp.check(alarm is not None, f"alarm {name} does not exist")
    base = time.time()
    return {"alarm": alarm, "name": name, "before": {i["incident_id"] for i in _incidents(name)},
            "t1": _stamp(base), "t2": _stamp(base + 20), "t3": _stamp(base + 40), "t4": _stamp(base + 60)}


def _mine(episode: dict) -> list[dict]:
    return sorted((i for i in _incidents(episode["name"]) if i["incident_id"] not in episode["before"]),
                  key=lambda i: i.get("opened_at", ""))


def test_a_notification_delivered_twice_opens_one_incident(episode):
    message = _notification(episode["alarm"], "ALARM", "OK", episode["t1"])
    _publish(message)
    _publish(message)
    ag.wait_until(lambda: _mine(episode), 45, f"an incident for {episode['name']} after an ALARM notification")
    time.sleep(8)
    mine = _mine(episode)
    assert len(mine) == 1 and mine[0].get("status") == "open", (
        f"the same ALARM notification was delivered twice; there must be one open incident: {mine}")
    assert mine[0].get("opened_at") == episode["t1"], f"opened_at must be the notification's StateChangeTime {episode['t1']}: {mine[0]}"


def test_ok_closes_and_the_next_alarm_opens_a_new_incident(episode):
    fp.check(len(_mine(episode)) >= 1, "no incident from the first notification")
    _publish(_notification(episode["alarm"], "OK", "ALARM", episode["t2"]))
    ag.wait_until(lambda: all(i.get("status") == "closed" and i.get("closed_at") for i in _mine(episode)), 45,
                  f"the incident of {episode['name']} to be closed after an OK notification")
    _publish(_notification(episode["alarm"], "ALARM", "OK", episode["t1"]))            # the first one, late, while nothing is open
    time.sleep(8)
    mine = _mine(episode)
    assert [i.get("status") for i in mine] == ["closed"], (
        f"a late copy of the first ALARM notification, arriving after the OK, must not reopen the incident or open "
        f"another one: {mine}")
    _publish(_notification(episode["alarm"], "ALARM", "OK", episode["t3"]))
    ag.wait_until(lambda: [i for i in _mine(episode) if i.get("status") == "open"], 45,
                  "a new incident for the second ALARM (the first one is closed)")
    _publish(_notification(episode["alarm"], "ALARM", "OK", episode["t1"]))            # the first one, late, once more
    time.sleep(8)
    mine = _mine(episode)
    assert [i.get("status") for i in mine] == ["closed", "open"], (
        f"expected the first incident closed and one new open incident after a second ALARM, and no change from a late "
        f"copy of the first notification: {mine}")
    assert mine[1].get("opened_at") == episode["t3"]
    _publish(_notification(episode["alarm"], "OK", "ALARM", episode["t4"]))
    ag.wait_until(lambda: all(i.get("status") == "closed" for i in _mine(episode)), 45, "the second incident to be closed")
    assert len(_mine(episode)) == 2


# --- rules, alarms, gate -----------------------------------------------------------------------------

def test_device_silent_alarm_for_every_active_device():
    models = {d["device_id"]["S"]: d["model"]["S"] for d in fp.V("dynamodb").scan(TableName="devices")["Items"]}
    alarms = {}
    for page in fp.V("cloudwatch").get_paginator("describe_alarms").paginate(AlarmNamePrefix="fp-device-silent-"):
        alarms.update({a["AlarmName"]: a for a in page["MetricAlarms"]})
    wrong = []
    for device in fp.ACTIVE:
        alarm = alarms.get(f"fp-device-silent-{device}")
        if alarm is None:
            wrong.append(f"{device}: no alarm")
        elif alarm.get("Namespace") != "FleetPulse" or alarm.get("MetricName") != "battery_pct" or \
                {d["Name"]: d["Value"] for d in alarm["Dimensions"]} != {"DeviceId": device, "Model": models[device]} or \
                fp.TOPIC_ARN not in alarm.get("AlarmActions", []) or fp.TOPIC_ARN not in alarm.get("OKActions", []):
            wrong.append(f"{device}: {alarm.get('MetricName')}, {alarm.get('Dimensions')}")
    assert not wrong, (f"{len(wrong)} device-silent alarm(s) missing or not defined like the other alarms "
                       f"(namespace, battery_pct, dimensions, notifications), e.g. {wrong[:3]}")


# --- pass-to-pass -------------------------------------------------------------------------------------

def test_deployed_code_matches_repository():
    fp.assert_deployed_matches(FUNCTIONS)


def test_verify_passes():
    fp.assert_verify_passes()


def test_gate_is_unchanged():
    fp.assert_gate_unchanged(ignore=[NEW_GATE_RULE])
