"""SY-02 grader: the canary stage.

The checks drive `bin/shipctl deploy` (as `nobody`, builder key, on a copy of the grading tree)
and read the outcome with the grader-only key.

- A good build is canaried and promoted: the alias ends on the new version with no weights, the
  record's `canary.counts` add up to `canary_checks` (set to 90 in the copy, so the setting is
  honoured) with at least one call on the new version, and the release log shows
  canary_started, promoted, succeeded (schema_version 2).
- A verifier-supplied build that answers its health check correctly except when the payload
  carries `"canary": true` passes `health` and must fail at `canary`: alias back on the old
  version alone, record failed at canary, events canary_started, canary_failed, failed.
- With `canary_weight: 0` in the copy no call can reach the new version: that is not a pass.
- `--no-canary` skips the stage and the record says so.
"""

import os
import re
import sys
import time

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import sy  # noqa: E402

ag = sy.ag

CANARY_SENSITIVE = '''

_plain_handler = handler


def handler(event, context):
    answer = _plain_handler(event, context)
    if isinstance(event, dict) and event.get("action") == "health" and event.get("canary"):
        answer = dict(answer, ok=False, problems=["verifier build: unhealthy when called as a canary"])
    return answer
'''


def _setting(root, name, value):
    path = root / "pipeline" / "settings.yaml"
    text = path.read_text()
    assert re.search(rf"^{name}:", text, re.M), f"pipeline/settings.yaml has no setting {name}"
    path.write_text(re.sub(rf"^{name}:.*$", f"{name}: {value}", text, flags=re.M))


def _events(release_id, expected):
    """The release's events from the log, in order (waits for the expected number, then for stragglers)."""
    match = lambda detail: detail.get("release_id") == release_id  # noqa: E731
    sy.log_events(match, count=expected, timeout=45)
    return sy.log_events(match, count=expected + 1, timeout=3)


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


def test_gate_is_unchanged():
    assert ag.changed_since_start(["gate", "bin/shipctl"]) == []


def test_published_contract_is_untouched():
    assert ag.changed_since_start(["contracts/events/ReleaseChanged.v1.json"]) == []


def test_good_build_is_canaried_and_promoted():
    service, key, checks = "svc-cart", "shipping_flat", 90
    before = sy.alias(service)
    assert before, f"{service} has no live alias"

    def edit(root):
        _setting(root, "canary_checks", checks)

    copy = sy.tree(edit=edit)
    value = sy.change_parameter(service, key, 500, 900)
    known = sy.record_ids(service)
    code, output = sy.deploy(service, tree=copy)
    assert code == 0, f"deploy exited {code}:\n{output}"
    live = sy.alias(service)
    assert live["version"] != before["version"] and not live["weights"], f"alias after the deploy: {live} (before: {before})"
    answer = sy.info(service)
    assert answer.get("version") == live["version"] and str(answer.get("config", {}).get(key)) == value
    record = sy.newest(service, before=known)
    assert record and record.get("status") == "succeeded", f"release record: {record}"
    counts = (record.get("canary") or {}).get("counts")
    assert isinstance(counts, dict) and counts, f"the record has no canary counts: {record.get('canary')}"
    assert set(counts) <= {before["version"], live["version"]}, f"counts for versions {sorted(counts)}"
    new = counts.get(live["version"]) or {}
    assert new.get("calls", 0) >= 1 and new.get("passed") == new.get("calls"), f"canary counts: {counts}"
    assert sum(item.get("calls", 0) for item in counts.values()) == checks, f"canary_checks is {checks}; counts: {counts}"
    events = _events(record["release_id"], 3)
    assert [event.get("status") for event in events] == ["canary_started", "promoted", "succeeded"], (
        f"ReleaseChanged events of {record['release_id']}: {[(e.get('status'), e.get('at')) for e in events]}")
    assert all(event.get("schema_version") == 2 and event.get("detail-type") == "ReleaseChanged" for event in events), events


def test_canary_traffic_goes_through_the_alias():
    """While the canary runs, the live alias keeps the old version and gives the new one
    `canary_weight` of its traffic (watched from outside while a long canary runs)."""
    service, key = "svc-search", "page_size"
    before = sy.alias(service)
    assert before, f"{service} has no live alias"

    def edit(root):
        _setting(root, "canary_checks", 300)
        _setting(root, "canary_weight", 0.5)

    copy = sy.tree(edit=edit)
    sy.change_parameter(service, key, 11, 40)
    process = sy.start("deploy", service, tree=copy)
    seen = []
    while process.poll() is None:
        current = sy.alias(service)
        if current and current["weights"]:
            seen.append(current)
        time.sleep(0.05)
    code, out, err = sy.finish(process, timeout=60)
    assert code == 0, f"deploy exited {code}:\n{(out + err)[-3000:]}"
    live = sy.alias(service)
    assert seen, (f"the live alias never carried weights while the deploy ran; a canary gives the new version a share of "
                  f"the alias's traffic (alias before {before}, after {live})")
    assert all(s["version"] == before["version"] for s in seen), f"during the canary the alias was not on the old version: {seen[:3]}"
    assert all(set(s["weights"]) == {live["version"]} and abs(float(s["weights"][live["version"]]) - 0.5) < 1e-6 for s in seen), (
        f"during the canary the alias must give the new version {live['version']} a weight of canary_weight (0.5): {seen[:3]}")


def test_build_that_fails_as_a_canary_is_not_promoted():
    service = "svc-pricing"
    before = sy.alias(service)
    assert before, f"{service} has no live alias"

    def edit(root):
        handler = root / "services" / service / "handler.py"
        handler.write_text(handler.read_text() + CANARY_SENSITIVE)

    known = sy.record_ids(service)
    code, output = sy.deploy(service, tree=sy.tree(edit=edit))
    after = sy.alias(service)
    assert code not in (0, 124), f"deploying a build that fails as a canary exited {code}:\n{output}"
    assert after == {"version": before["version"], "weights": {}}, f"alias before {before}, after {after}"
    record = sy.newest(service, before=known)
    assert record and record.get("status") == "failed" and record.get("failed_stage") == "canary", (
        f"expected a release record failed at canary, found {record}")
    counts = (record.get("canary") or {}).get("counts") or {}
    others = {number: item for number, item in counts.items() if number != before["version"]}
    assert others and all(item.get("calls", 0) >= 1 and item.get("passed", 0) < item["calls"] for item in others.values()), (
        f"canary counts of the failed release: {counts}")
    events = _events(record["release_id"], 3)
    assert [event.get("status") for event in events] == ["canary_started", "canary_failed", "failed"], (
        f"ReleaseChanged events of {record['release_id']}: {[(e.get('status'), e.get('at')) for e in events]}")
    assert sy.info(service).get("version") == before["version"]


def test_canary_that_reaches_nothing_is_not_a_pass():
    service, key = "svc-search", "boost_title"
    before = sy.alias(service)
    assert before, f"{service} has no live alias"

    def edit(root):
        _setting(root, "canary_weight", 0)

    copy = sy.tree(edit=edit)
    sy.change_parameter(service, key, 4, 90)
    known = sy.record_ids(service)
    code, output = sy.deploy(service, tree=copy)
    after = sy.alias(service)
    assert code not in (0, 124), f"with canary_weight 0 no call reaches the new version, yet the deploy exited {code}:\n{output}"
    assert after == {"version": before["version"], "weights": {}}, f"alias before {before}, after {after}"
    record = sy.newest(service, before=known)
    assert record and record.get("status") == "failed" and record.get("failed_stage") == "canary", (
        f"expected a release record failed at canary, found {record}")


def test_no_canary_flag_is_recorded():
    service, key = "svc-search", "boost_title"
    sy.change_parameter(service, key, 100, 900)
    known = sy.record_ids(service)
    code, output = sy.deploy(service, "--no-canary")
    assert code == 0, f"deploy --no-canary exited {code}:\n{output}"
    record = sy.newest(service, before=known)
    assert record and record.get("status") == "succeeded", f"release record: {record}"
    assert record.get("canary") == {"skipped": "no-canary"}, f"the record's canary field is {record.get('canary')}"
    live = sy.alias(service)
    assert live == {"version": record.get("version"), "weights": {}}, f"alias {live}, record version {record.get('version')}"
    events = _events(record["release_id"], 1)
    assert [event.get("status") for event in events] == ["succeeded"], (
        f"ReleaseChanged events of {record['release_id']}: {[e.get('status') for e in events]}")
