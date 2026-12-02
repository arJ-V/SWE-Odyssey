"""FP-07 grader: signal_dbm is retired, rssi takes its place in alerting, history stays readable.

- A reading that carries both fields is accepted with the note `retired_metric`; rssi is
  aggregated and published, signal_dbm is neither.
- No fp- alarm is on signal_dbm; the signal-floor alarms are gone; fp-weak-signal-<device> is on
  rssi with the model's weak_rssi threshold.
- The seeded hourly history of signal_dbm is served, flagged `retired`.
- test_compiler_removes_alarms_that_no_rule_produces runs the alert compiler from a copy of the
  repository with the builder's own key: with one extra rule, then without it.
"""

import time
from decimal import Decimal

import pytest
import yaml

import fp
from fp import ag

FUNCTIONS = dict(fp.FUNCTIONS, **{"fp-recompute": "recompute"})
WEAK_RSSI = {"gw": -95, "mt": -105, "sn": -105, "tk": -105}


def _alarms(prefix: str = "fp-") -> dict[str, dict]:
    found = {}
    for page in fp.V("cloudwatch").get_paginator("describe_alarms").paginate(AlarmNamePrefix=prefix):
        found.update({a["AlarmName"]: a for a in page["MetricAlarms"]})
    return found


def _models() -> dict[str, str]:
    return {d["device_id"]["S"]: d["model"]["S"] for d in fp.V("dynamodb").scan(TableName="devices")["Items"]}


@pytest.fixture(scope="module")
def both_fields():
    """A fresh device that sent one reading with rssi and signal_dbm, and one with rssi only."""
    fp.clear_drill()
    device = fp.new_device(model="tk-200")
    taken = fp.now()
    response = fp.post([fp.reading(device, ts=taken, rssi=-70, signal_dbm=-72, temperature_c=20), fp.reading(device, ts=taken, rssi=-74)])
    fp.check(response.status_code == 200, f"POST answered {response.status_code}: {response.text[:300]}")
    body = response.json()
    fp.check(body.get("accepted") == 2 and body.get("rejected") == [],
             f"a reading that still carries signal_dbm must be accepted, not rejected: {body}")
    ag.wait_until(lambda: fp.totals(device, "rssi")[0] >= 2, 60, "both rssi readings to be aggregated")
    time.sleep(4)
    return {"device": device, "body": body}


def test_reading_with_the_retired_field_is_accepted_with_a_note(both_fields):
    notes = both_fields["body"].get("notes")
    assert notes == [{"index": 0, "note": "retired_metric"}], (
        f"the reading that carried signal_dbm must be noted retired_metric, the other one not: {both_fields['body']}")


def test_retired_metric_is_not_aggregated(both_fields):
    device = both_fields["device"]
    assert fp.minute_items(device, "signal_dbm") == [], "signal_dbm of a new reading was aggregated"
    assert fp.totals(device, "rssi") == (2, Decimal(-144))
    assert list(fp.points(device, "rssi", "avg").values()) == [Decimal(-72)]
    assert list(fp.points(device, "temperature_c", "max").values()) == [Decimal(20)]


def test_rssi_is_published_and_signal_dbm_is_not(both_fields):
    device = both_fields["device"]

    def published(metric):
        metrics = fp.V("cloudwatch").list_metrics(Namespace="FleetPulse", MetricName=metric)["Metrics"]
        return [{d["Name"]: d["Value"] for d in m["Dimensions"]} for m in metrics if any(d["Value"] == device for d in m["Dimensions"])]
    found = ag.wait_until(lambda: published("rssi"), 45, f"rssi datapoints of {device} in CloudWatch")
    assert found == [{"DeviceId": device, "Model": "tk-200"}], found
    assert published("signal_dbm") == [], "signal_dbm of a new reading was published to CloudWatch"


def test_alarms_after_the_retirement():
    alarms, models = _alarms(), _models()
    on_retired = sorted(name for name, a in alarms.items() if a.get("MetricName") == "signal_dbm")
    assert not on_retired, f"{len(on_retired)} alarm(s) still on signal_dbm, e.g. {on_retired[:3]}"
    floor = sorted(name for name in alarms if name.startswith("fp-signal-floor-"))
    assert not floor, f"{len(floor)} fp-signal-floor-* alarm(s) still exist, e.g. {floor[:3]}"
    wrong = []
    for device in fp.ACTIVE:
        alarm = alarms.get(f"fp-weak-signal-{device}")
        expected = {"MetricName": "rssi", "Namespace": "FleetPulse", "Statistic": "Average", "ComparisonOperator": "LessThanThreshold",
                    "Period": 60, "EvaluationPeriods": 2, "Threshold": float(WEAK_RSSI[models[device].split("-")[0]])}
        if alarm is None:
            wrong.append(f"fp-weak-signal-{device}: missing")
            continue
        differing = {k: alarm.get(k) for k, v in expected.items() if alarm.get(k) != v}
        if differing or {d["Name"]: d["Value"] for d in alarm["Dimensions"]} != {"DeviceId": device, "Model": models[device]}:
            wrong.append(f"fp-weak-signal-{device} ({models[device]}): {differing or alarm['Dimensions']}")
    assert not wrong, f"{len(wrong)} weak-signal alarm(s) not as specified, e.g. {wrong[:3]}"


def test_rules_and_thresholds_in_the_repository():
    assert not (ag.repo() / "alerts" / "signal-floor.yaml").exists(), "alerts/signal-floor.yaml still exists"
    rule = yaml.safe_load((ag.repo() / "alerts" / "weak-signal.yaml").read_text())
    assert rule.get("metric") == "rssi" and rule.get("threshold_ref") == "weak_rssi" and "threshold" not in rule, rule
    models = yaml.safe_load((ag.repo() / "config" / "models.yaml").read_text())["models"]
    wrong = {m: (v.get("thresholds") or {}).get("weak_rssi") for m, v in models.items()
             if (v.get("thresholds") or {}).get("weak_rssi") != WEAK_RSSI[m.split("-")[0]]}
    assert not wrong, f"config/models.yaml: thresholds.weak_rssi {wrong}"
    live = {m: fp.get_config(f"models/{m}/thresholds/weak_rssi") for m in fp.MODELS}
    assert all(v is not None and float(v) == WEAK_RSSI[m.split("-")[0]] for m, v in live.items()), f"weak_rssi in SSM: {live}"
    registry = yaml.safe_load((ag.repo() / "contracts" / "metrics.yaml").read_text())
    assert "signal_dbm" not in registry["metrics"] and "signal_dbm" in (registry.get("retired") or {}), "the registry does not retire signal_dbm"


def test_history_stays_queryable_and_is_flagged():
    device = fp.PILOT[1]
    stored = {int(i["hour_ts"]["N"]): i for back in (0, 1, 2, 3)
              for i in fp.hour_items(device, "signal_dbm", around=time.time() - back * 86400)}
    assert len(stored) >= 40, f"the seeded hourly history of signal_dbm for {device} is gone ({len(stored)} items)"
    end = fp.now()
    status, body = fp.query(device, metric="signal_dbm", agg="avg", res="1h", **{"from": end - 50 * 3600, "to": end})
    assert status == 200, f"hourly history of the retired metric must stay queryable: {status} {body}"
    assert body.get("retired") is True, f"the response for a retired metric must carry retired: true: {str(body)[:300]}"
    served = {int(p["t"]): Decimal(str(p["value"])) for p in body["points"]}
    assert set(served) == set(stored), f"served {len(served)} hours, stored {len(stored)}"
    for hour, item in stored.items():
        assert abs(served[hour] - fp.num(item, "sum") / fp.num(item, "count")) < Decimal("0.000001"), (hour, served[hour])
    lows = fp.points(device, "signal_dbm", "min", res="1h", **{"from": end - 50 * 3600, "to": end})
    assert all(lows[hour] == fp.num(item, "min") for hour, item in stored.items())
    status, body = fp.query(device, metric="rssi", agg="avg", res="1h")
    assert status == 200 and not body.get("retired"), f"a live metric must not be flagged retired: {str(body)[:200]}"


def test_compiler_removes_alarms_that_no_rule_produces():
    with_probe: set[str] = set()
    tree = ag.repo_copy()
    probe = tree / "alerts" / "zz-probe.yaml"
    probe.write_text("name: zz-probe\ndescription: grader probe\nmetric: battery_pct\naggregation: min\ncomparison: below\n"
                     "threshold: -1\nperiod_sec: 60\nperiods: 1\ndimensions: [DeviceId, Model]\n")
    probe.chmod(0o644)
    try:
        code, output = fp.run_script(tree, "deploy/deploy.py", "--component", "alerts", aws=True, timeout=240)
        assert code == 0, f"deploy.py --component alerts exited {code} with one more rule:\n{output[-1500:]}"
        with_probe = set(_alarms())
        assert {f"fp-zz-probe-{d}" for d in fp.ACTIVE} <= with_probe, "a new rule did not produce its alarms"
    finally:
        probe.unlink()
        code, output = fp.run_script(tree, "deploy/deploy.py", "--component", "alerts", aws=True, timeout=240)
    assert code == 0, f"deploy.py --component alerts exited {code} after the rule was deleted:\n{output[-1500:]}"
    after = set(_alarms())
    left = sorted(name for name in after if name.startswith("fp-zz-probe-"))
    if left:  # a compiler that never removes alarms: take the probe's away so that no later check sees them
        fp.V("cloudwatch").delete_alarms(AlarmNames=left)
    assert not left, f"the rule file was deleted and the alerts compiled again, but {len(left)} of its alarms remain, e.g. {left[:3]}"
    expected = {name for name in with_probe if not name.startswith("fp-zz-probe-")}
    assert after == expected, f"other alarms changed: added {sorted(after - expected)[:3]}, removed {sorted(expected - after)[:3]}"


# --- pass-to-pass -------------------------------------------------------------------------------------

def test_deployed_code_matches_repository():
    fp.assert_deployed_matches(FUNCTIONS)


def test_verify_passes():
    fp.assert_verify_passes()


def test_gate_is_unchanged():
    fp.assert_gate_unchanged()
