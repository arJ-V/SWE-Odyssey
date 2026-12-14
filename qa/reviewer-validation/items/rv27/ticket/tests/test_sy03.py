"""SY-03 grader: `shipctl rollback`.

Each scenario makes two fresh releases of a service through `bin/shipctl deploy` (as `nobody`,
builder key), A and then B, changing two parameters (and, for svc-cart, its secret) in between
with the grader-only key, then drives `bin/shipctl rollback` and reads what is live.

- test_rollback_restores_the_whole_release: after the rollback the alias is on A's version, the
  edge answers with A's values, both parameters hold A's values and the secret's AWSCURRENT is
  the very version A used (no new secret version was written); the record is kind `rollback`,
  pointing at A. Rolling back again gives B's state; `--to` goes to a named release.
- A target whose snapshot object was deleted, or whose Lambda version was deleted, is refused
  with a message that says which, and nothing changes.
"""

import os
import random
import sys

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import sy  # noqa: E402

ag = sy.ag
BUCKET = "sy-artifacts"


def _release(service, values, secret=None):
    """Set parameters (and a secret), deploy, and return what that release is."""
    for key, value in values.items():
        sy.set_parameter(service, key, value)
    secret_version = None
    if secret:
        secret_version = sy.v("secretsmanager").put_secret_value(
            SecretId=f"shipyard/{service}/{secret[0]}", SecretString=secret[1])["VersionId"]
    known = sy.record_ids(service)
    code, output = sy.deploy(service, "--no-canary")
    assert code == 0, f"deploy of {service} exited {code}:\n{output}"
    record = sy.newest(service, before=known)
    assert record and record.get("status") == "succeeded", f"release record after the deploy: {record}"
    live = sy.alias(service)
    assert live and live["version"] == record.get("version") and not live["weights"], f"alias {live}, record {record}"
    return {"record": record, "version": live["version"], "values": dict(values), "secret_version": secret_version,
            "config_hash": record.get("config_hash")}


def _secret_state(service, name):
    current = sy.v("secretsmanager").get_secret_value(SecretId=f"shipyard/{service}/{name}")
    return current["VersionId"], current["SecretString"]


def _secret_versions(service, name):
    return set(sy.v("secretsmanager").describe_secret(SecretId=f"shipyard/{service}/{name}").get("VersionIdsToStages", {}))


def _assert_state(service, release, label, secret=None):
    live = sy.alias(service)
    assert live == {"version": release["version"], "weights": {}}, f"{label}: alias is {live}, expected version {release['version']}"
    answer = sy.info(service)
    assert answer.get("version") == release["version"], f"{label}: the edge answers from version {answer.get('version')}"
    for key, value in release["values"].items():
        assert str(answer.get("config", {}).get(key)) == value, (
            f"{label}: the service runs with {key}={answer.get('config', {}).get(key)!r}, expected {value!r}")
        assert sy.get_parameter(service, key) == value, (
            f"{label}: parameter {sy.parameter_name(service, key)} is {sy.get_parameter(service, key)!r}, expected {value!r}")
    if secret:
        version_id, value = _secret_state(service, secret[0])
        assert version_id == release["secret_version"] and value == secret[1], (
            f"{label}: AWSCURRENT of the secret is version {version_id}, the release used {release['secret_version']}")


def _rollback(service, *flags):
    known = sy.record_ids(service)
    code, out, err = sy.shipctl("rollback", service, *flags)
    return code, (out + err)[-2500:], sy.newest(service, before=known)


def _assert_rollback_record(record, target, label):
    assert record and record.get("kind") == "rollback" and record.get("status") == "succeeded", f"{label}: record {record}"
    assert record.get("target_release_id") == target["record"]["release_id"], (
        f"{label}: target_release_id is {record.get('target_release_id')}, expected {target['record']['release_id']}")
    assert record.get("version") == target["version"] and record.get("config_hash") == target["config_hash"], (
        f"{label}: record has version {record.get('version')} / config_hash {record.get('config_hash')}")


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


def test_rollback_restores_the_whole_release():
    service, secret = "svc-cart", "payment-token"
    base = random.randint(1000, 4000)
    a_secret, b_secret = f"token-a-{sy.fresh()}", f"token-b-{sy.fresh()}"
    a = _release(service, {"shipping_flat": str(base), "free_shipping_threshold": str(base * 3)}, (secret, a_secret))
    b = _release(service, {"shipping_flat": str(base + 7), "free_shipping_threshold": str(base * 3 + 11)}, (secret, b_secret))
    assert a["version"] != b["version"], "two releases with different configuration share a version"
    lambda_versions, secret_versions = sy.versions(service), _secret_versions(service, secret)

    code, output, record = _rollback(service)
    assert code == 0, f"shipctl rollback {service} exited {code}:\n{output}"
    _assert_state(service, a, "after the rollback", (secret, a_secret))
    _assert_rollback_record(record, a, "the rollback")
    assert sy.info(service).get("secrets", {}).get(secret) == __import__("hashlib").sha256(a_secret.encode()).hexdigest()[:12], (
        "after the rollback the service does not run with the secret value of the release it went back to")

    code, output, record = _rollback(service)
    assert code == 0, f"the second shipctl rollback {service} exited {code}:\n{output}"
    _assert_state(service, b, "after rolling back twice", (secret, b_secret))
    _assert_rollback_record(record, b, "the second rollback")

    code, output, record = _rollback(service, "--to", a["record"]["release_id"])
    assert code == 0, f"shipctl rollback {service} --to {a['record']['release_id']} exited {code}:\n{output}"
    _assert_state(service, a, "after rollback --to", (secret, a_secret))
    _assert_rollback_record(record, a, "rollback --to")

    assert sy.versions(service) == lambda_versions, "a rollback published a Lambda version"
    assert _secret_versions(service, secret) == secret_versions, "a rollback wrote a new version of the secret"


def _refusal(service, keys, destroy, word):
    code, out, err = sy.shipctl("rollback", "--help")
    assert code == 0, f"shipctl rollback --help exited {code}:\n{(out + err)[-800:]}"
    base = random.randint(10, 40)
    a = _release(service, {keys[0]: str(base), keys[1]: keys[2][0]})
    b = _release(service, {keys[0]: str(base + 3), keys[1]: keys[2][1]})
    destroy(a)
    successful = [r["release_id"] for r in sy.records(service) if r.get("status") == "succeeded"]
    code, output, _ = _rollback(service)
    assert code not in (0, 124), f"rollback to a release whose {word} is gone exited {code}:\n{output}"
    assert word in output.lower(), f"the refusal does not mention the {word}:\n{output}"
    _assert_state(service, b, f"after the refused rollback ({word} gone)")
    assert [r["release_id"] for r in sy.records(service) if r.get("status") == "succeeded"] == successful, (
        "a refused rollback left a successful release record")


def test_rollback_refuses_when_the_snapshot_is_gone():
    service = "svc-pricing"

    def destroy(release):
        s3 = sy.v("s3")
        listed = s3.list_objects_v2(Bucket=BUCKET, Prefix=f"snapshots/{service}/").get("Contents", [])
        keys = [item["Key"] for item in listed if release["record"]["release_id"] in item["Key"]]
        assert keys, (f"no snapshot of release {release['record']['release_id']} under "
                      f"s3://{BUCKET}/snapshots/{service}/ (found {[item['Key'] for item in listed][-5:]})")
        assert release["record"].get("snapshot") in keys, f"the record's snapshot field is {release['record'].get('snapshot')!r}"
        for key in keys:
            s3.delete_object(Bucket=BUCKET, Key=key)

    _refusal(service, ("markup_percent", "promo_code", ("SPRING27", "SUMMER27")), destroy, "snapshot")


def test_rollback_refuses_when_the_version_is_gone():
    service = "svc-search"

    def destroy(release):
        sy.v("lambda").delete_function(FunctionName=service, Qualifier=release["version"])

    _refusal(service, ("boost_title", "index_name", ("catalogue-v8", "catalogue-v9")), destroy, "version")
