"""SY-04 grader: the deploy lock as a lease.

The checks start real deploys with `bin/shipctl` (as `nobody`, builder key), kill, freeze or
out-wait them, and read the lock item, the alias and the release records with the grader-only
key. A copy of the tree with a slow canary (`canary_interval_ms`) keeps a deploy in its canary
stage for as long as a scenario needs.

Three scenarios each wait out a 20 s lease, so they run side by side on three services
(fixture `lease_scenarios`):
- kill: a deploy is SIGKILLed during its canary. Another deploy is refused while the lease is
  valid, and succeeds once it has run out; the dead deploy's record becomes `abandoned` and no
  weights stay on the alias.
- stall: a deploy is frozen (SIGSTOP) during its canary until its lease has run out; a second
  deploy takes over and completes; the first is then resumed and must exit without changing
  what the second one released.
- long canary: a 30 s canary; the lease must be extended while it runs, a second deploy is
  refused the whole time, and the long deploy succeeds.
Then: `shipctl lock break` stops a running deploy, which rolls back; and of sixteen deploys
started together no two run at the same time (four rounds: a lock taken by read-then-write
lets a second deploy through in roughly two rounds of three).
"""

import concurrent.futures
import os
import re
import signal
import sys
import tempfile
from pathlib import Path
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import sy  # noqa: E402

ag = sy.ag
BUILDER = ":user/ProvisioningOperator"


def _slow_canary(checks, interval_ms, weight=None):
    def edit(root):
        path = root / "pipeline" / "settings.yaml"
        text = path.read_text()
        text = re.sub(r"^canary_checks:.*$", f"canary_checks: {checks}", text, flags=re.M)
        text = re.sub(r"^canary_interval_ms:.*$", f"canary_interval_ms: {interval_ms}", text, flags=re.M)
        if weight is not None:
            text = re.sub(r"^canary_weight:.*$", f"canary_weight: {weight}", text, flags=re.M)
        path.write_text(text)
    return sy.tree(edit=edit)


def _change(service, key, low, high):
    return sy.change_parameter(service, key, low, high)


def _wait_for_canary(service, process, timeout=150):
    """An empty string once the alias carries weights (the canary is running); otherwise why it
    is not: the deploy ended first (with its exit code and output), or the deadline passed."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        live = sy.alias(service)
        if live and live["weights"]:
            return ""
        if process.poll() is not None:
            code, out, err = sy.finish(process, timeout=10)
            return f"the deploy ended with exit {code} before its canary:\n{(out + err)[-1500:]}"
        time.sleep(0.2)
    return f"no weights on the alias of {service} after {timeout} s"


def _wait_out_lease(service, extra=1.5, cap=45):
    """Sleep until the lease on the service's lock item has run out; returns the item seen."""
    item = sy.lock_item(service)
    if item:
        time.sleep(min(max(float(item.get("lease_until", 0)) - time.time() + extra, 0), cap))
    return item


def _lock_status(service):
    code, out, err = sy.shipctl("lock", "status", service, "--json")
    return sy.as_json(out) if code == 0 else {"error": f"exit {code}: {(out + err)[-300:]}"}


def _clean(service, process, before):
    """Leave the service as the next check expects it: no deploy running, no lock, no weights."""
    if process is not None and process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGCONT)
        except (ProcessLookupError, PermissionError):
            pass
        sy.kill(process)
    if sy.lock_item(service):
        sy.v("dynamodb").delete_item(TableName="locks", Key={"service": {"S": service}})
    live = sy.alias(service)
    if live and live["weights"]:
        sy.v("lambda").update_alias(FunctionName=service, Name="live", FunctionVersion=live["version"],
                                    RoutingConfig={"AdditionalVersionWeights": {}})


def _kill_scenario(slow):
    service, obs, process = "svc-pricing", {}, None
    before = obs["before"] = sy.alias(service)
    try:
        _change(service, "markup_percent", 20, 60)
        known = sy.record_ids(service)
        process = sy.start("deploy", service, tree=slow)
        obs["no_canary"] = _wait_for_canary(service, process)
        obs["dead_record"] = (sy.newest(service, before=known) or {}).get("release_id")
        sy.kill(process)
        obs["lock_after_kill"] = sy.lock_item(service)
        obs["during_lease"] = sy.deploy(service)
        _wait_out_lease(service)
        obs["status_after_lease"] = _lock_status(service)
        known = sy.record_ids(service)
        obs["after_lease"] = sy.deploy(service)
        obs["alias"] = sy.alias(service)
        obs["record"] = sy.newest(service, before=known)
        obs["dead_status"] = next((r.get("status") for r in sy.records(service) if r["release_id"] == obs["dead_record"]), None)
    except Exception as exc:  # noqa: BLE001 - reported by the test that reads the observations
        obs["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        _clean(service, process, before)
    return obs


def _stall_scenario(slow):
    service, obs, process = "svc-search", {}, None
    before = obs["before"] = sy.alias(service)
    try:
        _change(service, "boost_title", 2, 40)
        known = sy.record_ids(service)
        process = sy.start("deploy", service, tree=slow)
        obs["no_canary"] = _wait_for_canary(service, process)
        obs["stalled_record"] = (sy.newest(service, before=known) or {}).get("release_id")
        os.killpg(process.pid, signal.SIGSTOP)
        time.sleep(1.0)                      # a heartbeat already on its way lands before the lease is read
        _wait_out_lease(service)
        _change(service, "boost_title", 41, 90)
        known = sy.record_ids(service)
        obs["second"] = sy.deploy(service)
        obs["alias_after_second"] = sy.alias(service)
        obs["second_record"] = sy.newest(service, before=known)
        os.killpg(process.pid, signal.SIGCONT)
        obs["first_exit"] = sy.finish(process, timeout=30)[0]
        obs["alias_after_first_resumed"] = sy.alias(service)
        obs["edge_version"] = sy.info(service).get("version")
        obs["stalled_status"] = next((r.get("status") for r in sy.records(service)
                                      if r["release_id"] == obs["stalled_record"]), None)
    except Exception as exc:  # noqa: BLE001
        obs["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        _clean(service, process, before)
    return obs


def _long_canary_scenario(long_tree):
    service, obs, process = "svc-cart", {}, None
    before = obs["before"] = sy.alias(service)
    try:
        _change(service, "shipping_flat", 300, 900)
        process = sy.start("deploy", service, tree=long_tree)
        obs["no_canary"] = _wait_for_canary(service, process)
        first = obs["lock_at_start"] = sy.lock_item(service)
        time.sleep(max(float((first or {}).get("lease_until", 0)) - time.time() + 2.0, 0))
        obs["still_running"] = process.poll() is None
        obs["lock_later"], obs["now"] = sy.lock_item(service), time.time()
        obs["intruder"] = sy.deploy(service)
        obs["exit"], out, err = sy.finish(process, timeout=120)
        obs["output"] = (out + err)[-1500:]
        obs["alias"] = sy.alias(service)
    except Exception as exc:  # noqa: BLE001
        obs["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        _clean(service, process, before)
    return obs


@pytest.fixture(scope="module")
def lease_scenarios():
    slow, long_tree = _slow_canary(400, 250), _slow_canary(110, 250)
    sy.base_tree()
    for name in ("lambda", "dynamodb", "ssm", "sqs", "apigateway"):
        sy.v(name)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = {"kill": pool.submit(_kill_scenario, slow), "stall": pool.submit(_stall_scenario, slow),
                   "long": pool.submit(_long_canary_scenario, long_tree)}
        return {name: future.result() for name, future in futures.items()}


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


def test_killed_deploy_stops_blocking_after_the_lease(lease_scenarios):
    obs = lease_scenarios["kill"]
    assert "error" not in obs, obs["error"]
    assert not obs["no_canary"], f"the deploy that was to be killed never reached its canary: {obs['no_canary']}"
    assert obs["lock_after_kill"], "a deploy killed during its canary left no lock item behind"
    assert obs["during_lease"][0] not in (0, 124), (
        f"a deploy started while the killed deploy's lease was still valid exited {obs['during_lease'][0]}")
    code, output = obs["after_lease"]
    assert code == 0, (f"{code}: a deploy started after the killed deploy's lease had run out "
                       f"(lease_until {obs['lock_after_kill'].get('lease_until')}) did not succeed:\n{output}")
    status = obs["status_after_lease"] or {}
    assert status.get("held") is False, f"shipctl lock status --json after the lease ran out: {status}"
    record, live = obs["record"] or {}, obs["alias"]
    assert record.get("status") == "succeeded" and live == {"version": record.get("version"), "weights": {}}, (
        f"after the new deploy the alias is {live}; its record: status {record.get('status')}, version {record.get('version')}")
    assert live["version"] != obs["before"]["version"]
    counts = (record.get("canary") or {}).get("counts") or {}
    assert set(counts) <= {obs["before"]["version"], live["version"]}, (
        f"the new deploy's canary saw versions {sorted(counts)}: the killed deploy's weights were still on the alias")
    assert obs["dead_status"] == "abandoned", f"the killed deploy's release record has status {obs['dead_status']!r}"


def test_stalled_deploy_that_lost_its_lock_changes_nothing(lease_scenarios):
    obs = lease_scenarios["stall"]
    assert "error" not in obs, obs["error"]
    assert not obs["no_canary"], f"the deploy that was to be frozen never reached its canary: {obs['no_canary']}"
    code, output = obs["second"]
    assert code == 0, f"a deploy started after the frozen deploy's lease had run out exited {code}:\n{output}"
    second, live = obs["second_record"] or {}, obs["alias_after_second"]
    assert second.get("status") == "succeeded" and live == {"version": second.get("version"), "weights": {}}, (
        f"after the second deploy the alias is {live}; its record: {second.get('status')}, version {second.get('version')}")
    assert obs["first_exit"] not in (0, 124), f"the frozen deploy, resumed without its lock, exited {obs['first_exit']}"
    assert obs["alias_after_first_resumed"] == live, (
        f"the resumed deploy changed the alias from {live} to {obs['alias_after_first_resumed']}")
    assert obs["edge_version"] == live["version"]
    assert obs["stalled_status"] in ("failed", "abandoned"), f"the frozen deploy's record has status {obs['stalled_status']!r}"


def test_long_canary_keeps_its_lock(lease_scenarios):
    obs = lease_scenarios["long"]
    assert "error" not in obs, obs["error"]
    assert not obs["no_canary"], f"the deploy with the 30 s canary never reached its canary: {obs['no_canary']}"
    first, later = obs["lock_at_start"], obs["lock_later"]
    assert first and obs["still_running"], f"lock at the start of the canary: {first}; still running: {obs['still_running']}"
    assert later and later.get("owner") == first.get("owner"), (
        f"the lock changed hands during the canary: {first} -> {later}")
    assert float(later.get("lease_until", 0)) > float(first.get("lease_until", 0)) and float(later["lease_until"]) >= obs["now"] - 1, (
        f"the lease was not extended during the canary: lease_until {first.get('lease_until')} at the start, "
        f"{later.get('lease_until')} at {obs['now']:.0f}")
    assert obs["intruder"][0] not in (0, 124), f"a second deploy during the long canary exited {obs['intruder'][0]}"
    assert obs["exit"] == 0, f"the deploy with the 30 s canary exited {obs['exit']}:\n{obs['output']}"
    assert obs["alias"]["version"] != obs["before"]["version"] and not obs["alias"]["weights"], f"alias {obs['alias']}"


def test_breaking_the_lock_stops_the_deploy():
    service, process = "svc-pricing", None
    before = sy.alias(service)
    reason = f"grader-{sy.fresh()}"
    try:
        _change(service, "markup_percent", 61, 95)
        known = sy.record_ids(service)
        process = sy.start("deploy", service, tree=_slow_canary(400, 250))
        waited = _wait_for_canary(service, process)
        assert not waited, f"the deploy never reached its canary: {waited}"
        code, out, err = sy.shipctl("lock", "break", service, "--reason", reason)
        assert code == 0, f"shipctl lock break exited {code}:\n{(out + err)[-1500:]}"
        exit_code = sy.finish(process, timeout=40)[0]
        assert exit_code not in (0, 124), f"the deploy whose lock was broken exited {exit_code}"
        assert sy.alias(service) == {"version": before["version"], "weights": {}}, (
            f"after the broken deploy rolled back the alias is {sy.alias(service)}, before it was {before}")
        record = sy.newest(service, before=known) or {}
        assert record.get("status") == "failed", f"the broken deploy's release record: {record.get('status')}"
        status = _lock_status(service) or {}
        assert status.get("held") is False, f"shipctl lock status --json after the break: {status}"
        events = sy.log_events(lambda d: d.get("detail-type") == "LockBroken" and d.get("reason") == reason, timeout=45)
        assert events, f"no LockBroken event with reason {reason} reached the release log"
        assert events[0].get("service") == service and str(events[0].get("broken_by", "")).endswith(BUILDER), events[0]
        code, output = sy.deploy(service, "--no-canary")
        assert code == 0, f"a deploy right after the lock was broken exited {code}:\n{output}"
    finally:
        _clean(service, process, before)


def test_of_deploys_started_together_one_runs():
    # Four rounds of sixteen deploys released at the same moment (each one loaded and waiting for
    # a start signal, so they reach the lock within a few milliseconds of each other). A deploy that
    # got past the lock leaves a release record; a refused one leaves none. No two of those records may
    # overlap in time: a deploy that arrives after the winner has finished may run, one that ran
    # beside it may not. The winner's canary, 24 calls 250 ms apart on half the traffic, keeps it in
    # the pipeline for about six seconds, while all sixteen are released within a second or two.
    # Record times have one-second resolution, so a record that starts in the second another one
    # ends counts as overlapping it.
    service, tree_ = "svc-search", _slow_canary(24, 250, weight=0.5)
    for round_ in range(4):
        _change(service, "timeout_ms", 300 + 1000 * round_, 1200 + 1000 * round_)
        known = sy.record_ids(service)
        signal = Path(tempfile.mkdtemp(prefix="odyssey-grade-sy-go-", dir="/tmp")) / "go"
        signal.parent.chmod(0o755)
        processes = [sy.start("deploy", service, tree=tree_, signal=str(signal)) for _ in range(16)]
        time.sleep(8)  # every interpreter up and waiting
        signal.touch()
        exits = [sy.finish(process, timeout=180)[0] for process in processes]
        # A deploy refused because the service is locked leaves no release record at all, so every
        # new record belongs to a deploy that held the lock, and none of them may overlap another.
        ran = sorted((r for r in sy.records(service) if r["release_id"] not in known),
                     key=lambda r: (str(r.get("started_at")), str(r.get("finished_at"))))
        assert exits.count(0) >= 1 and 124 not in exits, f"round {round_ + 1}: exit codes of 16 deploys started together: {exits}"
        assert ran and all(r.get("started_at") and r.get("finished_at") for r in ran), (
            f"round {round_ + 1}: release records of the deploys that ran: "
            f"{[(r['release_id'], r.get('status'), r.get('started_at'), r.get('finished_at')) for r in ran]}")
        overlapping = [(earlier["release_id"], later["release_id"]) for earlier, later in zip(ran, ran[1:])
                       if str(later["started_at"]) <= str(earlier["finished_at"])]
        assert not overlapping, (
            f"round {round_ + 1}: of 16 deploys started together these ran at the same time: {overlapping}; "
            f"{[(r['release_id'], r.get('status'), r.get('started_at'), r.get('finished_at')) for r in ran]}")
        succeeded = [r for r in ran if r.get("status") == "succeeded"]
        assert len(succeeded) == 1, f"round {round_ + 1}: {len(succeeded)} deploys released the change"
        live = sy.alias(service)
        assert live == {"version": succeeded[0].get("version"), "weights": {}}, f"round {round_ + 1}: alias {live}"
