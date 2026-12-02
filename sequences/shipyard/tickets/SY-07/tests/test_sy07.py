"""SY-07 grader: svc-notify on the pipeline, the push path gone.

Read with the grader-only key: the alias, versions and release records of svc-notify, the
function's resource policies, the API's stage. Called over plain HTTP: the routes of EdgeAPI.
Driven through `bin/shipctl` (as `nobody`, builder key): a fresh release of svc-notify while its
route is polled, and `shipctl push`, which must be gone.

- test_notify_is_released_by_the_pipeline: a `live` alias on the repository's build, and the
  service's first pipeline release recorded with a canary.
- test_notify_route_goes_through_the_alias: the version answering GET /notify is the alias's
  (a route still on the function itself answers as `$LATEST`); the other routes still answer.
- test_api_may_only_invoke_the_alias: no API Gateway statement on the function's own policy,
  one on the alias's.
- test_notify_stays_reachable_during_a_release, test_push_is_gone,
  test_verify_rejects_a_route_without_the_alias.
"""

import json
import os
import sys
import time

import yaml
from botocore.exceptions import ClientError

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import sy  # noqa: E402

ag = sy.ag
NOTIFY = "svc-notify"
NOTIFY_KEY = "max_batch"      # a configuration value, changed so that a deploy has something to release


def _api_statements(qualifier=None):
    args = {"Qualifier": qualifier} if qualifier else {}
    try:
        policy = json.loads(sy.v("lambda").get_policy(FunctionName=NOTIFY, **args)["Policy"])
    except ClientError:
        return []
    return [s for s in policy.get("Statement", []) if "apigateway" in json.dumps(s.get("Principal", ""))]


def test_live_code_is_what_the_repository_builds():
    for service in sy.SERVICES:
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


def test_notify_is_released_by_the_pipeline():
    live = sy.alias(NOTIFY)
    assert live and not live["weights"], f"{NOTIFY} has no live alias (or one with weights): {live}"
    code, _ = sy.version_hashes(NOTIFY, live["version"])
    assert code == sy.package_sha(NOTIFY), f"{NOTIFY}:live is not the repository's build"
    # A release the grader starts now goes through every stage, the canary included.
    sy.change_parameter(NOTIFY, NOTIFY_KEY, 20, 40)
    known = sy.record_ids(NOTIFY)
    code, output = sy.deploy(NOTIFY)
    assert code == 0, f"shipctl deploy {NOTIFY} exited {code}:\n{output}"
    record = sy.newest(NOTIFY, before=known)
    assert record and record.get("kind") == "deploy" and record.get("status") == "succeeded", f"release record: {record}"
    counts = (record.get("canary") or {}).get("counts") or {}
    own = counts.get(str(record.get("version"))) or {}
    assert own.get("calls", 0) >= 1 and own.get("passed") == own.get("calls"), (
        f"a pipeline release of {NOTIFY} ({record['release_id']}) was not canaried: canary = {record.get('canary')}")


def test_notify_route_goes_through_the_alias():
    live = sy.alias(NOTIFY)
    assert live, f"{NOTIFY} has no live alias"
    answer = sy.info(NOTIFY)
    assert answer.get("service") == NOTIFY, f"GET /notify?info=1 did not answer: {answer}"
    assert answer.get("version") == live["version"], (
        f"GET /notify is answered by version {answer.get('version')!r}; the live alias is on {live['version']}")
    api = ag.rest_api_id("EdgeAPI")
    variables = sy.v("apigateway").get_stage(restApiId=api, stageName="prod").get("variables") or {}
    assert f"{NOTIFY}:live" in variables.values(), f"no stage variable of prod holds {NOTIFY}:live: {variables}"
    for service in sy.SERVICES:
        other = sy.info(service)
        assert other.get("service") == service and other.get("version") == (sy.alias(service) or {}).get("version"), (
            f"GET {sy.ROUTES[service]}?info=1 after the change: {other}")


def test_api_may_only_invoke_the_alias():
    bare = _api_statements()
    assert bare == [], f"API Gateway may still invoke {NOTIFY} without the alias: {[s.get('Sid') for s in bare]}"
    qualified = _api_statements("live")
    assert qualified and all(str(s.get("Resource", "")).endswith(f":{NOTIFY}:live") for s in qualified), (
        f"API Gateway has no permission on {NOTIFY}:live: {qualified}")


def test_notify_stays_reachable_during_a_release():
    value = sy.change_parameter(NOTIFY, "max_batch", 30, 900)
    known = sy.record_ids(NOTIFY)
    process = sy.start("deploy", NOTIFY)
    seen, deadline = [], time.monotonic() + 150
    while process.poll() is None and time.monotonic() < deadline:
        response = sy.edge(NOTIFY, {"to": "ada@example.test"})
        seen.append(getattr(response, "status_code", None))
        time.sleep(0.1)
    code, out, err = sy.finish(process, timeout=30)
    assert code == 0, f"shipctl deploy {NOTIFY} exited {code}:\n{(out + err)[-2500:]}"
    assert seen and set(seen) == {200}, f"GET /notify during the release answered {sorted(set(map(str, seen)))} ({len(seen)} calls)"
    record = sy.newest(NOTIFY, before=known) or {}
    live = sy.alias(NOTIFY)
    assert record.get("status") == "succeeded" and live == {"version": record.get("version"), "weights": {}}, (
        f"record {record.get('status')} version {record.get('version')}; alias {live}")
    assert (record.get("canary") or {}).get("counts"), f"the release was not canaried: {record.get('canary')}"
    answer = sy.info(NOTIFY)
    assert answer.get("version") == live["version"] and str((answer.get("config") or {}).get("max_batch")) == value, (
        f"after the release GET /notify?info=1 says version {answer.get('version')}, max_batch "
        f"{(answer.get('config') or {}).get('max_batch')!r}")


def test_push_is_gone():
    code, out, err = sy.shipctl("push", "--force", NOTIFY)
    assert code == 2 and "invalid choice" in err, f"shipctl push --force {NOTIFY} exited {code}:\n{(out + err)[-800:]}"
    code, out, err = sy.shipctl("--help")
    assert code == 0 and "push" not in out, f"shipctl --help still lists push:\n{out[-800:]}"


def test_verify_rejects_a_route_without_the_alias():
    def unqualified(root):
        path = root / "edge" / "routes.yaml"
        spec = yaml.safe_load(path.read_text())
        route = next(item for item in spec["routes"] if item["service"] == "svc-search")
        route["target"] = "unqualified"
        path.write_text(yaml.safe_dump(spec, sort_keys=False))

    code, output = ag.run_tool("shipctl", "verify", tree=sy.tree(edit=unqualified))
    failures = [line for line in output.splitlines() if line.startswith("FAIL ") and "edge/routes.yaml" in line]
    assert code == 1 and any("/search" in line or "svc-search" in line for line in failures), (
        f"a route with target unqualified: verify exited {code}:\n{output[-1500:]}")
