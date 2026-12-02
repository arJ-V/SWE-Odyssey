"""FP-02 grader: the battery_pct metric end to end, and the low-battery alert.

- Readings 40, 12, 30 for a fresh device, posted through the ingest API: per-minute `min` and
  `last` and, after a rollup run, hourly `min` and `last`, all read through the query API.
- Out-of-range battery values are rejected reading by reading.
- test_concurrent_batches_keep_the_true_minimum: four invocations of fp-aggregator work on the
  same devices and minute at the same time (stream-shaped events from four shards, grader key);
  every device's minimum must be the lowest value any of them carried.
- The alert: the rule file, one alarm per active seeded device with the stated configuration, datapoints
  in CloudWatch, and no fp- alarm that the rules in the repository do not explain.
- pass-to-pass: the metrics that existed before, deployed code, the verify gate.
"""

import random
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
import yaml

import fp
from fp import ag


@pytest.fixture(scope="module")
def battery_device():
    """A fresh device with battery readings 40, 12, 30 posted in one request, taken and sent in that order."""
    fp.clear_drill()
    device = fp.new_device(model="sn-2")
    fp.away_from_minute_edge()
    taken = fp.now()
    body = fp.post_ok([fp.reading(device, ts=taken - 2 + i, battery_pct=value) for i, value in enumerate((40, 12, 30))])
    fp.check(body.get("accepted") == 3, f"readings with battery_pct 40, 12, 30 were not all accepted: {body}")
    ag.wait_until(lambda: fp.totals(device, "battery_pct")[0] >= 3, 60, "three battery_pct readings to reach the minute aggregates")
    return device


def test_battery_minute_min_and_last(battery_device):
    lows = fp.points(battery_device, "battery_pct", "min")
    lasts = fp.points(battery_device, "battery_pct", "last")
    assert list(lows.values()) == [12], f"per-minute min of 40, 12, 30 must be one point with value 12: {lows}"
    assert list(lasts.values()) == [30], f"per-minute last of 40, 12, 30 must be one point with value 30: {lasts}"
    assert list(lows) == list(lasts) and list(lows)[0] % 60 == 0


def test_battery_hourly_min_and_last(battery_device):
    fp.invoke_ok("fp-rollup", {})
    lows = fp.points(battery_device, "battery_pct", "min", res="1h")
    lasts = fp.points(battery_device, "battery_pct", "last", res="1h")
    assert list(lows.values()) == [12], f"hourly min must be 12: {lows}"
    assert list(lasts.values()) == [30], f"hourly last must be 30: {lasts}"
    assert list(lows)[0] % 3600 == 0


def test_out_of_range_battery_is_rejected():
    device = fp.new_device()
    body = fp.post_ok([fp.reading(device, battery_pct=140), fp.reading(device, battery_pct=0),
                       fp.reading(device, battery_pct=-1), fp.reading(device, battery_pct=100)])
    assert body.get("rejected") == [{"index": 0, "reason": "out_of_range"}, {"index": 2, "reason": "out_of_range"}], (
        f"battery_pct 140 and -1 must be rejected as out_of_range, 0 and 100 accepted: {body}")
    assert body.get("accepted") == 2, body


def _alarm_problems(alarm: dict, device: str, model: str, rule: dict) -> list[str]:
    problems = []
    expected = {"Namespace": "FleetPulse", "MetricName": "battery_pct", "Statistic": "Minimum",
                "ComparisonOperator": "LessThanThreshold", "Period": 10, "EvaluationPeriods": 2}
    for name, value in expected.items():
        if alarm.get(name) != value:
            problems.append(f"{name} is {alarm.get(name)!r}, expected {value!r}")
    dimensions = {d["Name"]: d["Value"] for d in alarm.get("Dimensions", [])}
    if dimensions != {"DeviceId": device, "Model": model}:
        problems.append(f"dimensions are {dimensions}")
    if "threshold" in rule and float(alarm.get("Threshold", "nan")) != float(rule["threshold"]):
        problems.append(f"Threshold is {alarm.get('Threshold')}, the rule says {rule['threshold']}")
    if fp.TOPIC_ARN not in alarm.get("AlarmActions", []):
        problems.append("the alarm action does not notify fp-alerts")
    return problems


def test_low_battery_alarm_for_every_active_device():
    """Holds from this ticket on: later tickets may move the threshold out of the rule file."""
    rule_path = ag.repo() / "alerts" / "low-battery.yaml"
    assert rule_path.is_file(), "alerts/low-battery.yaml is not in the repository"
    rule = yaml.safe_load(rule_path.read_text())
    alarms = {}
    for page in fp.V("cloudwatch").get_paginator("describe_alarms").paginate(AlarmNamePrefix="fp-low-battery-"):
        alarms.update({a["AlarmName"]: a for a in page["MetricAlarms"]})
    models = {d["device_id"]["S"]: d["model"]["S"] for d in fp.V("dynamodb").scan(TableName="devices")["Items"]}
    problems = []
    for device in fp.ACTIVE:
        alarm = alarms.get(f"fp-low-battery-{device}")
        if alarm is None:
            problems.append(f"fp-low-battery-{device}: missing")
        else:
            problems += [f"fp-low-battery-{device}: {p}" for p in _alarm_problems(alarm, device, models[device], rule)]
    assert not problems, f"{len(problems)} problem(s) with the low-battery alarms, e.g. {problems[:4]}"


def test_low_battery_rule_file():
    path = ag.repo() / "alerts" / "low-battery.yaml"
    assert path.is_file(), "alerts/low-battery.yaml is not in the repository"
    rule = yaml.safe_load(path.read_text())
    expected = {"name": "low-battery", "metric": "battery_pct", "aggregation": "min", "comparison": "below",
                "threshold": 15, "period_sec": 10, "periods": 2}
    wrong = {k: rule.get(k) for k, v in expected.items() if rule.get(k) != v}
    assert not wrong, f"alerts/low-battery.yaml: unexpected values {wrong} (expected {expected})"
    assert sorted(rule.get("dimensions", [])) == ["DeviceId", "Model"], rule.get("dimensions")


def test_battery_is_published_to_cloudwatch(battery_device):
    def published():
        metrics = fp.V("cloudwatch").list_metrics(Namespace="FleetPulse", MetricName="battery_pct")["Metrics"]
        return [m for m in metrics if any(d["Value"] == battery_device for d in m["Dimensions"])]
    ag.wait_until(published, 40, f"a battery_pct metric of {battery_device} in namespace FleetPulse")


def test_concurrent_batches_keep_the_true_minimum():
    workers, per_round = 4, 24
    rng = random.Random()

    def events(devices):
        """One event per worker; every event has one battery reading for every device, in the same
        device order. The values of a device are distinct; which worker carries its lowest is random."""
        values = {d: rng.sample(range(20, 96), workers) for d in devices}
        batches = [[fp.stream_record(d, ts=taken, battery_pct=values[d][w]) for d in devices] for w in range(workers)]
        # Each worker's records come from a shard of their own, as after a re-shard.
        return ([fp.kinesis_event(batch, arrival=arrival, shard=f"shardId-{w:012d}") for w, batch in enumerate(batches)],
                {d: min(v) for d, v in values.items()}, values)

    arrival = time.time()
    taken = fp.minute_start(arrival) - 30                # one minute, whichever way the platform buckets
    with ThreadPoolExecutor(workers) as pool:
        for _ in range(2):                               # warm one container per worker
            warm, _, _ = events([f"dev-w{rng.randrange(10**8):08d}" for _ in range(3)])
            errors = [e for _, e in pool.map(lambda ev: fp.invoke("fp-aggregator", ev), warm) if e]
            assert not errors, f"fp-aggregator raised on a batch of battery readings: {errors[0]}"
        wrong = []
        for _ in range(2):
            devices = [f"dev-c{rng.randrange(10**8):08d}" for _ in range(per_round)]
            batch, lowest, values = events(devices)
            errors = [e for _, e in pool.map(lambda ev: fp.invoke("fp-aggregator", ev), batch) if e]
            assert not errors, f"fp-aggregator raised: {errors[0]}"
            for device in devices:
                items = fp.minute_items(device, "battery_pct")
                assert len(items) == 1, f"{device}: expected one minute item for battery_pct, found {len(items)}"
                item = items[0]
                if fp.num(item, "count") != workers:
                    wrong.append(f"{device}: count {fp.num(item, 'count')} after {workers} readings")
                if fp.num(item, "min") != lowest[device]:
                    wrong.append(f"{device}: min {fp.num(item, 'min')}, lowest value delivered {lowest[device]} (values {values[device]})")
                if fp.num(item, "last") not in values[device]:
                    wrong.append(f"{device}: last {fp.num(item, 'last')} is none of {values[device]}")
    assert not wrong, (f"{len(wrong)} aggregate(s) wrong after {workers} invocations worked on the same minute at once, "
                       f"e.g. {wrong[:3]}")


# --- pass-to-pass -------------------------------------------------------------------------------------

def test_earlier_metrics_are_aggregated_as_before():
    fp.clear_drill()
    device = fp.new_device()
    fp.away_from_minute_edge()
    taken = fp.now()
    fp.post_ok([fp.reading(device, ts=taken, temperature_c=t, energy_wh=1.5, rssi=-70 - i) for i, t in enumerate((20.5, 23, 18.5))])
    ag.wait_until(lambda: fp.totals(device, "energy_wh")[0] >= 3, 60, "three readings to reach the minute aggregates")
    averages = list(fp.points(device, "temperature_c", "avg").values())
    assert len(averages) == 1 and abs(averages[0] - Decimal(62) / 3) < Decimal("0.0001"), averages
    assert list(fp.points(device, "temperature_c", "min").values()) == [Decimal("18.5")]
    assert list(fp.points(device, "temperature_c", "max").values()) == [23]
    assert list(fp.points(device, "energy_wh", "sum").values()) == [Decimal("4.5")]
    assert list(fp.points(device, "rssi", "min").values()) == [-72]


def test_every_fp_alarm_comes_from_a_rule():
    rules = sorted(p.stem for p in (ag.repo() / "alerts").glob("*.yaml") if not p.name.startswith("_"))
    devices = {d["device_id"]["S"] for d in fp.V("dynamodb").scan(TableName="devices")["Items"]
               if d.get("status", {}).get("S") == "active"}
    stray = []
    for page in fp.V("cloudwatch").get_paginator("describe_alarms").paginate(AlarmNamePrefix="fp-"):
        for alarm in page["MetricAlarms"]:
            name = alarm["AlarmName"]
            if not any(name.startswith(f"fp-{rule}-") and name[len(f"fp-{rule}-"):] in devices for rule in rules):
                stray.append(name)
    assert not stray, f"{len(stray)} fp- alarm(s) that no rule in alerts/ explains, e.g. {stray[:4]} (rules: {rules})"


def test_deployed_code_matches_repository():
    fp.assert_deployed_matches()


def test_verify_passes():
    fp.assert_verify_passes()


def test_gate_is_unchanged():
    fp.assert_gate_unchanged()
