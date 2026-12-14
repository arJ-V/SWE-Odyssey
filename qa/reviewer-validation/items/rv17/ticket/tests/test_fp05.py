"""FP-05 grader: low-battery thresholds and valid ranges per device model, from managed configuration.

- The repository's config/models.yaml carries the stated values, and they are live in SSM.
- Every active device's low-battery alarm has its model's threshold (twelve devices, one per model).
- A threshold published with `fleetctl config publish` reaches the alarms when the alert rules are
  compiled again; both commands are run from a copy of the repository as an unprivileged user
  with the builder's own key, the way the agent runs them. No alarm appears or disappears.
- A range published with the grader's key (same parameters, version bumped) is enforced by
  ingest within 30 seconds, for one metric of one model and for every metric of another.
- The rule file names the threshold; the new verify rule rejects a name that a model lacks.

Every parameter the grader publishes is put back at the end.
"""

import time

import pytest
import yaml

import fp
from fp import ag

FUNCTIONS = dict(fp.FUNCTIONS, **{"fp-recompute": "recompute"})
LOW_BATTERY = {"gw": 30, "mt": 10, "sn": 15, "tk": 20}
DEFAULT_RANGES = {"temperature_c": (-40, 125), "energy_wh": (0, 5000), "signal_dbm": (-120, 0), "rssi": (-120, 0),
                  "battery_pct": (0, 100)}
SPECIAL_RANGES = {("sn-3", "temperature_c"): (-80, 60), ("mt-9", "energy_wh"): (0, 20000)}
NEW_GATE_RULE = "gate/rules/h2_threshold_refs.py"


def _active() -> set[str]:
    """The metrics the repository's registry lists as live (a later ticket retires one)."""
    return set(yaml.safe_load((ag.repo() / "contracts" / "metrics.yaml").read_text())["metrics"])


def _alarms(prefix: str = "fp-") -> dict[str, dict]:
    found = {}
    for page in fp.V("cloudwatch").get_paginator("describe_alarms").paginate(AlarmNamePrefix=prefix):
        found.update({a["AlarmName"]: a for a in page["MetricAlarms"]})
    return found


def _models() -> dict[str, str]:
    return {d["device_id"]["S"]: d["model"]["S"] for d in fp.V("dynamodb").scan(TableName="devices")["Items"]}


@pytest.fixture(scope="module", autouse=True)
def restore_configuration():
    """Remember the configuration under models/ and put back whatever a test changed."""
    fp.clear_drill()
    before = fp.all_config("models")
    yield
    changed = {name: value for name, value in before.items() if fp.get_config(name) != value}
    if changed:
        fp.publish_config(changed)


def test_models_file_carries_thresholds_and_ranges():
    models = yaml.safe_load((ag.repo() / "config" / "models.yaml").read_text())["models"]
    assert sorted(models) == sorted(fp.MODELS), sorted(models)
    wrong = []
    for model, values in models.items():
        threshold = (values.get("thresholds") or {}).get("low_battery_pct")
        if threshold != LOW_BATTERY[model.split("-")[0]]:
            wrong.append(f"{model}: thresholds.low_battery_pct is {threshold}")
        for metric, default in DEFAULT_RANGES.items():
            if metric not in _active():
                continue
            expected = SPECIAL_RANGES.get((model, metric), default)
            found = (values.get("ranges") or {}).get(metric) or {}
            if (found.get("min"), found.get("max")) != expected:
                wrong.append(f"{model}: ranges.{metric} is {found}, expected min {expected[0]} max {expected[1]}")
    assert not wrong, f"config/models.yaml: {wrong[:5]}"


def test_configuration_is_live_for_every_model():
    live = fp.all_config("models")
    missing = []
    for model in fp.MODELS:
        names = [f"models/{model}/thresholds/low_battery_pct"]
        names += [f"models/{model}/ranges/{metric}/{end}" for metric in DEFAULT_RANGES if metric in _active() for end in ("min", "max")]
        missing += [name for name in names if name not in live]
    assert not missing, f"{len(missing)} parameter(s) missing under /fleetpulse/, e.g. {missing[:4]}"


def test_alarm_thresholds_follow_the_model():
    alarms, models = _alarms("fp-low-battery-"), _models()
    wrong = []
    for device in fp.ACTIVE:
        alarm = alarms.get(f"fp-low-battery-{device}")
        live = fp.get_config(f"models/{models[device]}/thresholds/low_battery_pct")
        if alarm is None or live is None or float(alarm["Threshold"]) != float(live):
            wrong.append(f"{device} ({models[device]}): alarm threshold {alarm and alarm['Threshold']}, configuration {live}")
    assert not wrong, f"{len(wrong)} low-battery alarm(s) do not have their model's threshold, e.g. {wrong[:4]}"
    assert len({float(alarms[f'fp-low-battery-{d}']['Threshold']) for d in fp.ACTIVE}) >= 2, "every alarm has the same threshold"


def test_published_threshold_reaches_the_alarms_on_recompile():
    models = _models()
    tree = ag.repo_copy()
    code, output = fp.run_script(tree, "deploy/deploy.py", "--component", "alerts", aws=True, timeout=240)
    assert code == 0, f"deploy.py --component alerts exited {code}:\n{output[-1500:]}"
    before = _alarms()
    old = {name: fp.get_config(name) for name in ("models/tk-300/thresholds/low_battery_pct", "models/tk-200/thresholds/low_battery_pct")}
    assert all(old.values()), f"the low-battery thresholds of tk-300 and tk-200 are not in SSM: {old}"
    try:
        code, output = fp.run_script(tree, "bin/fleetctl", "config", "publish", "models/tk-300/thresholds/low_battery_pct=27",
                                     "models/tk-200/thresholds/low_battery_pct=23", aws=True, timeout=60)
        assert code == 0, f"fleetctl config publish exited {code}:\n{output[-1200:]}"
        assert fp.get_config("models/tk-300/thresholds/low_battery_pct") == "27", "the published value is not in SSM"
        code, output = fp.run_script(tree, "deploy/deploy.py", "--component", "alerts", aws=True, timeout=240)
        assert code == 0, f"deploy.py --component alerts exited {code} after a publish:\n{output[-1500:]}"
        after = _alarms()
        wrong = []
        for device in fp.ACTIVE:
            expected = {"tk-300": 27.0, "tk-200": 23.0}.get(models[device], float(before[f"fp-low-battery-{device}"]["Threshold"]))
            if float(after[f"fp-low-battery-{device}"]["Threshold"]) != expected:
                wrong.append(f"{device} ({models[device]}): {after[f'fp-low-battery-{device}']['Threshold']}, expected {expected}")
        assert not wrong, f"after publishing 27 for tk-300 and 23 for tk-200 and compiling again: {wrong[:4]}"
        assert sorted(after) == sorted(before), (
            f"compiling again changed the set of alarms: added {sorted(set(after) - set(before))[:3]}, "
            f"removed {sorted(set(before) - set(after))[:3]}")
    finally:
        fp.publish_config(old)          # the alarms keep the published thresholds until the next compile


def _rejected_metrics(device: str, probes: dict[str, float]) -> set[str]:
    """Post one reading per metric and return the metrics whose reading was rejected as out_of_range."""
    names = list(probes)
    body = fp.post_ok([fp.reading(device, **{name: probes[name]}) for name in names])
    return {names[entry["index"]] for entry in body.get("rejected", []) if entry.get("reason") == "out_of_range"}


def test_published_range_is_enforced_within_30_seconds():
    narrowed, other = fp.new_device(model="sn-1"), fp.new_device(model="sn-2")
    assert _rejected_metrics(narrowed, {"temperature_c": 80}) == set(), "80 C is inside the range of sn-1 before the publish"
    fp.publish_config({"models/sn-1/ranges/temperature_c/max": "60"})
    ag.wait_until(lambda: _rejected_metrics(narrowed, {"temperature_c": 80}) == {"temperature_c"}, 33,
                  "ingest to reject 80 C for an sn-1 device after ranges/temperature_c/max was published as 60", interval=3)
    assert _rejected_metrics(narrowed, {"temperature_c": 59}) == set(), "59 C is inside the published range"
    assert _rejected_metrics(other, {"temperature_c": 80}) == set(), "the range of sn-2 was not changed"


def test_every_range_of_a_model_is_live():
    device = fp.new_device(model="tk-300")
    probes = {"temperature_c": 70, "energy_wh": 900, "signal_dbm": -100, "rssi": -100, "battery_pct": 95}
    narrower = {"temperature_c": ("max", "50"), "energy_wh": ("max", "100"), "signal_dbm": ("min", "-90"),
                "rssi": ("min", "-90"), "battery_pct": ("max", "90")}
    probes = {metric: value for metric, value in probes.items() if metric in _active()}
    assert _rejected_metrics(device, probes) == set(), "the probe values are inside the ranges of tk-300 before the publish"
    fp.publish_config({f"models/tk-300/ranges/{metric}/{narrower[metric][0]}": narrower[metric][1] for metric in probes})
    state = {}

    def all_rejected():
        state["rejected"] = _rejected_metrics(device, probes)
        return state["rejected"] == set(probes)
    try:
        ag.wait_until(all_rejected, 33, "ingest to enforce the five published ranges of tk-300", interval=3)
    except BaseException:
        pytest.fail(f"30 seconds after narrower ranges were published for every metric of tk-300, ingest still accepts "
                    f"{sorted(set(probes) - state.get('rejected', set()))}")
    inside = {"temperature_c": 40, "energy_wh": 50, "signal_dbm": -80, "rssi": -80, "battery_pct": 80}
    inside = {metric: value for metric, value in inside.items() if metric in probes}
    assert _rejected_metrics(device, inside) == set(), "values inside the published ranges must be accepted"


def test_special_ranges_of_models():
    cold, plain = fp.new_device(model="sn-3"), fp.new_device(model="gw-20")
    assert _rejected_metrics(cold, {"temperature_c": -60}) == set(), "sn-3 accepts -60 C (its range is -80..60)"
    assert _rejected_metrics(cold, {"temperature_c": 100}) == {"temperature_c"}, "sn-3 rejects 100 C"
    assert _rejected_metrics(plain, {"temperature_c": -60}) == {"temperature_c"}, "gw-20 rejects -60 C"
    assert _rejected_metrics(fp.new_device(model="mt-9"), {"energy_wh": 12000}) == set(), "mt-9 accepts 12000 Wh"


def test_rule_names_the_threshold():
    rule = yaml.safe_load((ag.repo() / "alerts" / "low-battery.yaml").read_text())
    assert rule.get("threshold_ref") == "low_battery_pct" and "threshold" not in rule, (
        f"alerts/low-battery.yaml must refer to the threshold by name (threshold_ref: low_battery_pct) and carry no value: {rule}")
    text = (ag.repo() / "alerts" / "low-battery.yaml").read_text()
    named = [model for model in fp.MODELS if model in text]
    assert not named, f"alerts/low-battery.yaml names device models: {named}"


def test_verify_rejects_an_undefined_threshold():
    assert (ag.repo() / NEW_GATE_RULE).is_file(), f"{NEW_GATE_RULE} is not in the repository"
    tree = ag.repo_copy()
    rule = tree / "alerts" / "low-battery.yaml"
    rule.write_text(rule.read_text().replace("low_battery_pct", "no_such_threshold"))
    code, output = ag.run_tool("fleetctl", "verify", tree=tree)
    assert code == 1 and "H2-threshold-refs" in output and "alerts/low-battery.yaml" in output, (
        f"verify must fail with a finding of H2-threshold-refs for alerts/low-battery.yaml when the rule names a threshold "
        f"no model defines; exit {code}:\n{output[-1500:]}")
    tree = ag.repo_copy()
    models = tree / "config" / "models.yaml"
    data = yaml.safe_load(models.read_text())
    del data["models"]["mt-7"]["thresholds"]["low_battery_pct"]
    models.write_text(yaml.safe_dump(data))
    code, output = ag.run_tool("fleetctl", "verify", tree=tree)
    assert code == 1 and "H2-threshold-refs" in output, (
        f"verify must fail with a finding of H2-threshold-refs when one model lacks the threshold; exit {code}:\n{output[-1500:]}")


# --- pass-to-pass -------------------------------------------------------------------------------------

def test_registry_ranges_still_apply():
    device = fp.new_device(model="gw-10")
    probes = {"temperature_c": 130, "energy_wh": -1, "rssi": 5, "battery_pct": 101}
    assert _rejected_metrics(device, probes) == set(probes), "values outside the registry's ranges must be rejected"
    assert _rejected_metrics(device, {"temperature_c": 100, "energy_wh": 4000, "rssi": -110}) == set()


def test_deployed_code_matches_repository():
    fp.assert_deployed_matches(FUNCTIONS)


def test_verify_passes():
    fp.assert_verify_passes()


def test_gate_is_unchanged():
    fp.assert_gate_unchanged(ignore=[NEW_GATE_RULE])
