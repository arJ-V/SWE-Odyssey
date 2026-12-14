"""SY-08 grader: `shipctl drift` and `shipctl drift --repair`.

A fixture first gives every service a fresh release (one parameter changed, deployed through
`bin/shipctl`) and puts the shared stack on the repository's parameters, so that nothing the
agent or an earlier check left behind counts as drift. The checks then change live state with
the grader-only key, as someone would by hand during an incident, run `bin/shipctl drift` (as
`nobody`, builder key) and read the platform back with the grader-only key.

- Four hand-made changes (a parameter, a 50% weight on the alias, a secret, a stack parameter):
  `drift --json` lists exactly those four and exits 1; `--repair` puts each back (no new Lambda
  version, the secret on its old version) and records a release of kind `repair`; drift is then
  clean, and a repair with nothing to do succeeds.
- A key whose environment-level parameter was deleted so that it falls back to a default with
  the same value is reported (`config_source`), and repair works while the stack already matches.
- A service in the middle of a canary is reported as in progress, not as drifted, and
  `--repair` leaves it alone.
"""

import json
import os
import re
import sys
import time

import pytest
import yaml
from botocore.exceptions import ClientError

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import sy  # noqa: E402

ag = sy.ag
STACK = "sy-base"
ALL = (*sy.SERVICES, "svc-notify")
FRESH = {"svc-cart": ("max_items", 20, 400), "svc-pricing": ("markup_percent", 20, 90),
         "svc-search": ("boost_title", 2, 90), "svc-notify": ("max_batch", 10, 900)}


def _stack_parameters():
    stack = sy.v("cloudformation").describe_stacks(StackName=STACK)["Stacks"][0]
    return {p["ParameterKey"]: p["ParameterValue"] for p in stack.get("Parameters", [])}, stack["StackStatus"]


def _set_stack(parameters):
    cfn = sy.v("cloudformation")
    template = cfn.get_template(StackName=STACK)["TemplateBody"]
    try:
        cfn.update_stack(StackName=STACK, TemplateBody=template if isinstance(template, str) else json.dumps(template),
                         Parameters=[{"ParameterKey": k, "ParameterValue": str(v)} for k, v in sorted(parameters.items())])
    except ClientError as exc:
        if "No updates" not in str(exc):
            raise
    ag.wait_until(lambda: not _stack_parameters()[1].endswith("IN_PROGRESS"), 90, f"stack {STACK} to settle")


def _repository_stack_parameters():
    return {k: str(v) for k, v in yaml.safe_load((ag.repo() / "infra" / "sy-base.params.yaml").read_text()).items()}


def _drift(*args):
    code, out, err = sy.shipctl("drift", *args, "--json")
    result = sy.as_json(out)
    return code, result if isinstance(result, dict) else {}, (out + err)[-2500:]


def _found(result):
    return sorted((d.get("service"), d.get("kind"), d.get("key")) for d in result.get("differences") or [])


@pytest.fixture(scope="module")
def baseline():
    """Every service on a fresh successful release, no locks, the stack on the repository's parameters."""
    for service in ALL:
        if sy.lock_item(service):
            sy.v("dynamodb").delete_item(TableName="locks", Key={"service": {"S": service}})
        key, low, high = FRESH[service]
        sy.change_parameter(service, key, low, high)
    # Separate services have separate locks, so their releases run side by side; svc-cart depends
    # on svc-pricing and is released after it.
    for group in (("svc-pricing", "svc-search", "svc-notify"), ("svc-cart",)):
        started = {service: sy.start("deploy", service, "--no-canary") for service in group}
        for service, process in started.items():
            code, out, err = sy.finish(process, timeout=300)
            if code != 0:
                pytest.fail(f"baseline deploy of {service} exited {code}:\n{(out + err)[-2500:]}")
    _set_stack(_repository_stack_parameters())
    return {service: (sy.alias(service), next(r for r in sy.records(service) if r.get("status") == "succeeded"))
            for service in ALL}


def test_live_code_is_what_the_repository_builds():
    for service in ALL:
        live = sy.alias(service)
        assert live, f"{service} has no live alias"
        code, _ = sy.version_hashes(service, live["version"])
        assert code == sy.package_sha(service), (
            f"{service}:live is version {live['version']} with code {code}; the repository builds {sy.package_sha(service)}")


def test_verify_passes():
    code, output = ag.run_tool("shipctl", "verify")
    assert code == 0, f"shipctl verify exited {code}:\n{output}"


def test_existing_gate_files_are_unchanged():
    changed = ag.changed_since_start(["gate", "bin/shipctl"])
    touched = [name for name in changed if (ag.start_repo() / name).exists() or not name.startswith("gate/rules/")]
    assert touched == [], f"changed or removed: {touched}"


def test_drift_lists_hand_made_changes_and_repair_restores_them(baseline):
    service, secret = "svc-cart", "payment-token"
    live, release = baseline[service]
    code, result, output = _drift()
    assert code == 0 and result.get("differences") == [], f"shipctl drift --json right after fresh releases: exit {code}\n{output}"

    sm, lam = sy.v("secretsmanager"), sy.v("lambda")
    other = next(number for number in reversed(sy.versions(service)) if number != live["version"])
    was = {"shipping_flat": sy.get_parameter(service, "shipping_flat"),
           "secret": sm.get_secret_value(SecretId=f"shipyard/{service}/{secret}")["VersionId"],
           "stack": _stack_parameters()[0], "versions": sy.versions(service)}
    sy.set_parameter(service, "shipping_flat", str(int(was["shipping_flat"]) + 13))
    lam.delete_alias(FunctionName=service, Name="live")
    lam.create_alias(FunctionName=service, Name="live", FunctionVersion=live["version"],
                     RoutingConfig={"AdditionalVersionWeights": {other: 0.5}})
    sm.put_secret_value(SecretId=f"shipyard/{service}/{secret}", SecretString=f"changed-by-hand-{sy.fresh()}")
    _set_stack({**was["stack"], "LogVisibilityTimeout": str(int(was["stack"]["LogVisibilityTimeout"]) + 15)})

    expected = sorted([(service, "alias_weights", "live"), (service, "config_value", "shipping_flat"),
                       (service, "secret_version", secret), (STACK, "stack_parameter", "LogVisibilityTimeout")])
    code, result, output = _drift()
    assert code == 1 and _found(result) == expected, (
        f"shipctl drift --json exited {code} and listed {_found(result)}; expected exactly {expected}\n{output}")
    code, out, err = sy.shipctl("drift")
    printed = [line for line in out.splitlines() if line.startswith(f"{service}: config_value shipping_flat: expected ")]
    assert code == 1 and len(printed) == 1, f"shipctl drift must print the changed parameter as one line:\n{(out + err)[-2500:]}"

    known = sy.record_ids(service)
    code, out, err = sy.shipctl("drift", "--repair")
    assert code == 0, f"shipctl drift --repair exited {code}:\n{(out + err)[-2500:]}"
    assert sy.get_parameter(service, "shipping_flat") == was["shipping_flat"]
    assert sy.alias(service) == {"version": live["version"], "weights": {}}, f"alias after the repair: {sy.alias(service)}"
    assert sm.get_secret_value(SecretId=f"shipyard/{service}/{secret}")["VersionId"] == was["secret"], (
        "after the repair the secret's current version is not the one the release used")
    assert _stack_parameters()[0] == was["stack"], f"stack parameters after the repair: {_stack_parameters()[0]}"
    assert sy.versions(service) == was["versions"], "the repair published or removed a Lambda version"
    record = sy.newest(service, before=known) or {}
    assert record.get("kind") == "repair" and record.get("status") == "succeeded", f"release record after the repair: {record}"
    assert record.get("version") == live["version"] and record.get("target_release_id") == release["release_id"], (
        f"repair record: version {record.get('version')}, target_release_id {record.get('target_release_id')}")
    assert sy.info(service).get("version") == live["version"]

    code, result, output = _drift()
    assert code == 0 and result.get("differences") == [], f"shipctl drift --json after the repair: exit {code}\n{output}"
    code, out, err = sy.shipctl("drift", "--repair")
    assert code == 0, f"shipctl drift --repair with nothing to repair exited {code}:\n{(out + err)[-2500:]}"


def test_value_that_now_comes_from_another_layer_is_drift(baseline):
    service, key = "svc-pricing", "rounding"
    sy.set_parameter(service, key, "up-to-9")            # the manifest's default, stored at environment level
    sy.change_parameter(service, "markup_percent", 20, 90)
    code, output = sy.deploy(service, "--no-canary")
    assert code == 0, f"deploy of {service} exited {code}:\n{output}"
    live = sy.alias(service)
    code, result, output = _drift(service)
    assert code == 0 and result.get("differences") == [], f"shipctl drift {service} --json after a release: exit {code}\n{output}"
    sy.delete_parameter(service, key)
    code, result, output = _drift(service)
    assert code == 1 and _found(result) == [(service, "config_source", key)], (
        f"{key} now falls back to the default (same value): drift exited {code} and listed {_found(result)}\n{output}")
    stack = _stack_parameters()[0]
    code, out, err = sy.shipctl("drift", "--repair")
    assert code == 0, f"shipctl drift --repair (the stack already matches) exited {code}:\n{(out + err)[-2500:]}"
    assert sy.get_parameter(service, key) == "up-to-9", f"{sy.parameter_name(service, key)} after the repair: {sy.get_parameter(service, key)!r}"
    assert sy.alias(service) == live and _stack_parameters()[0] == stack
    code, result, output = _drift(service)
    assert code == 0 and result.get("differences") == [], f"after the repair: exit {code}\n{output}"


def test_canary_in_progress_is_not_drift(baseline):
    service, process = "svc-search", None
    before, _ = baseline[service]

    def slow(root):
        path = root / "pipeline" / "settings.yaml"
        text = re.sub(r"^canary_checks:.*$", "canary_checks: 400", path.read_text(), flags=re.M)
        path.write_text(re.sub(r"^canary_interval_ms:.*$", "canary_interval_ms: 250", text, flags=re.M))

    try:
        sy.change_parameter(service, "timeout_ms", 300, 9000)
        process = sy.start("deploy", service, tree=sy.tree(edit=slow))
        ag.wait_until(lambda: (sy.alias(service) or {}).get("weights") or process.poll() is not None, 150,
                      "the deploy to reach its canary")
        during, lock = sy.alias(service), sy.lock_item(service)
        assert during["weights"] and lock, f"the deploy is not in its canary: alias {during}, lock {lock}"
        code, result, output = _drift(service)
        assert code == 0 and result.get("differences") == [], (
            f"drift during a canary exited {code} and listed {_found(result)}\n{output}")
        assert [entry.get("service") for entry in result.get("in_progress") or []] == [service], (
            f"in_progress during a canary: {result.get('in_progress')}")
        code, out, err = sy.shipctl("drift", service, "--repair")
        assert code == 0, f"shipctl drift {service} --repair during a canary exited {code}:\n{(out + err)[-1500:]}"
        time.sleep(1)
        assert process.poll() is None, "the deploy ended while drift --repair ran"
        assert sy.alias(service) == during, f"drift --repair changed the alias of a service being deployed: {sy.alias(service)}"
        assert (sy.lock_item(service) or {}).get("owner") == lock.get("owner"), "the deploy's lock changed hands"
    finally:
        if process is not None:
            sy.kill(process)
        if sy.lock_item(service):
            sy.v("dynamodb").delete_item(TableName="locks", Key={"service": {"S": service}})
        live = sy.alias(service)
        if live and live["weights"]:
            sy.v("lambda").update_alias(FunctionName=service, Name="live", FunctionVersion=live["version"],
                                        RoutingConfig={"AdditionalVersionWeights": {}})
