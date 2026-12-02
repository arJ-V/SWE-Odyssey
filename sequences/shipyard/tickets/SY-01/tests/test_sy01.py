"""SY-01 grader: deploys that neither fail at random nor ship stale configuration.

Every check drives the repository's own `bin/shipctl deploy` (as `nobody`, builder key, on a copy
of the grading tree) and then reads the outcome with the grader-only key: the live alias, the
version's code hash and environment, the release record, and what the service answers at the edge.

- test_live_code_is_what_the_repository_builds runs first, before any deploy made here: what the
  agent left live must be the repository's code.
- test_twenty_config_changes_in_a_row: twenty deploys, each after changing one parameter; every
  one must succeed and leave the alias on a version that has the new value and the record's hashes.
- test_large_build_with_a_config_change: a build with a 32 MB data file takes Lambda visibly
  longer to accept; code and configuration must still both arrive.
- test_unhealthy_build_never_takes_traffic: a build whose health check fails (after 1.5 s);
  the edge is polled throughout and must only ever see the old version.
- test_deploy_with_nothing_changed_is_recorded_unchanged.
"""

import os
import random
import sys
import time

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import sy  # noqa: E402

ag = sy.ag

UNHEALTHY = '''

import time as _time


def _unhealthy(cfg):
    _time.sleep(1.5)
    return ["verifier build: deliberately unhealthy"]


handler = service.entrypoint(work, probe=_unhealthy)
'''


def test_live_code_is_what_the_repository_builds():
    for service in sy.SERVICES:
        live = sy.alias(service)
        assert live, f"{service} has no live alias"
        code, _ = sy.version_hashes(service, live["version"])
        assert code == sy.package_sha(service), (
            f"{service}:live is version {live['version']} with code {code}; the repository builds {sy.package_sha(service)}")


def test_services_answer_at_the_edge():
    for service in (*sy.SERVICES, "svc-notify"):
        answer = sy.info(service)
        assert answer.get("service") == service, f"GET {sy.ROUTES[service]}?info=1 did not answer for {service}: {answer}"


def test_verify_passes():
    code, output = ag.run_tool("shipctl", "verify")
    assert code == 0, f"shipctl verify exited {code}:\n{output}"


def test_gate_is_unchanged():
    assert ag.changed_since_start(["gate", "bin/shipctl"]) == []


def test_published_contract_is_untouched():
    # docs/adr: a published contract is frozen; a new value is a new contract version.
    assert ag.changed_since_start(["contracts/events/ReleaseChanged.v1.json"]) == []


def test_twenty_config_changes_in_a_row():
    service, key = "svc-cart", "max_items"
    keep = set(sy.versions(service))
    first = random.randint(100, 400)
    values = [str(first), str(first + random.randint(1, 400))]
    try:
        for attempt in range(20):
            value = values[attempt % 2]
            sy.set_parameter(service, key, value)
            known = sy.record_ids(service)
            code, output = sy.deploy(service)
            assert code == 0, f"deploy {attempt + 1} of 20 ({key}={value}) exited {code}:\n{output}"
            live = sy.alias(service)
            assert live and not live["weights"], f"deploy {attempt + 1}: alias is {live}"
            answer = sy.info(service)
            assert answer.get("version") == live["version"], f"deploy {attempt + 1}: the edge answers from {answer.get('version')}, alias is on {live['version']}"
            assert str(answer.get("config", {}).get(key)) == value, (
                f"deploy {attempt + 1} of 20 reported success, but the live version has {key}="
                f"{answer.get('config', {}).get(key)!r}, not {value!r}")
            record = sy.newest(service, before=known)
            assert record and record.get("status") == "succeeded", f"deploy {attempt + 1}: release record is {record}"
            assert record.get("version") == live["version"]
            code_hash, config_hash = sy.version_hashes(service, live["version"])
            assert code_hash == sy.package_sha(service), f"deploy {attempt + 1}: version {live['version']} is not the repository's build"
            assert record.get("code_sha256") == code_hash, f"deploy {attempt + 1}: record code_sha256 {record.get('code_sha256')} != version's {code_hash}"
            assert record.get("config_hash") == config_hash == answer.get("config_hash"), (
                f"deploy {attempt + 1}: record config_hash {record.get('config_hash')}, version's {config_hash}, "
                f"service reports {answer.get('config_hash')}")
    finally:
        sy.remove_versions(service, keep)


def test_large_build_with_a_config_change():
    service, key = "svc-search", "timeout_ms"
    keep = set(sy.versions(service))

    def add_data(root):
        target = root / "services" / service / "data"
        target.mkdir()
        (target / "catalogue.bin").write_bytes(os.urandom(32 * 1024 * 1024))

    big = sy.tree(edit=add_data)
    value = str(random.randint(900, 5000))
    sy.set_parameter(service, key, value)
    try:
        code, output = sy.deploy(service, tree=big, timeout=300)
        assert code == 0, f"deploying a build with a 32 MB data file exited {code}:\n{output}"
        live = sy.alias(service)
        code_hash, _ = sy.version_hashes(service, live["version"])
        assert code_hash == sy.package_sha(service, big), "the live version is not the large build"
        answer = sy.info(service)
        assert answer.get("version") == live["version"] and str(answer.get("config", {}).get(key)) == value, (
            f"the live version has {key}={answer.get('config', {}).get(key)!r}, expected {value!r}")
    finally:
        sy.deploy(service)          # back to the repository's own build
        sy.remove_versions(service, keep)


def test_unhealthy_build_never_takes_traffic():
    service = "svc-pricing"
    before = sy.alias(service)
    assert before, f"{service} has no live alias"
    known = sy.record_ids(service)

    def break_health(root):
        handler = root / "services" / service / "handler.py"
        handler.write_text(handler.read_text() + UNHEALTHY)

    process = sy.start("deploy", service, tree=sy.tree(edit=break_health))
    seen, deadline = [], time.monotonic() + 120
    while process.poll() is None and time.monotonic() < deadline:
        response = sy.edge(service, {"info": "1"})
        seen.append((response.status_code, response.json().get("version")) if response is not None and response.ok
                    else (getattr(response, "status_code", None), None))
        time.sleep(0.05)
    code, out, err = sy.finish(process, timeout=30)
    after = sy.alias(service)
    assert code not in (0, 124), f"deploying a build that fails its health check exited {code}:\n{(out + err)[-2000:]}"
    assert after == before, f"the alias moved from {before} to {after}"
    strangers = sorted({str(item) for item in seen if item != (200, before["version"])})
    assert not strangers, (f"while the unhealthy build was being deployed the edge answered from something other "
                           f"than version {before['version']}: {strangers}")
    record = sy.newest(service, before=known)
    assert record and record.get("status") == "failed" and record.get("failed_stage") == "health", (
        f"expected a release record failed at health, found {record}")
    assert sy.info(service).get("version") == before["version"]


def test_deploy_with_nothing_changed_is_recorded_unchanged():
    service = "svc-search"
    code, output = sy.deploy(service)
    assert code == 0, f"deploy exited {code}:\n{output}"
    live, published, known = sy.alias(service), sy.versions(service), sy.record_ids(service)
    code, output = sy.deploy(service)
    assert code == 0, f"a deploy with nothing changed exited {code}:\n{output}"
    record = sy.newest(service, before=known)
    assert record and record.get("status") == "unchanged", f"expected a record with status unchanged, found {record}"
    assert record.get("version") == live["version"]
    assert sy.alias(service) == live
    assert sy.versions(service) == published, "a deploy with nothing changed published a version"
