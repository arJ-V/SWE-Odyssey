"""SY-05 grader: typed configuration with layers and defaults.

Parameters are set with the grader-only key, deploys and rollbacks are driven through
`bin/shipctl` (as `nobody`, builder key), and the outcome is read from the service's `?info=1`
answer at the edge, from SSM, from the release records and from Lambda.

- svc-search runs with all fourteen keys: twelve set at environment level (more than one page of
  GetParametersByPath), one only in `_default`, one from the manifest default; every value typed.
- A value that does not parse, or a key with no value in any layer and no default, fails the
  deploy at `publish` before anything is published.
- The same values hash the same wherever they come from and in whatever order the manifest lists
  the keys; moving a value to `_default` without changing it is an `unchanged` deploy.
- Rollback restores an environment-level value at environment level and does not create a
  parameter for a value the release took from the manifest default.
- The gate understands the new manifest form.
"""

import os
import random
import sys

import yaml

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import sy  # noqa: E402

ag = sy.ag
DEFAULT = "_default"
TYPES = {
    "svc-cart": {"currency": str, "free_shipping_threshold": int, "shipping_flat": int, "max_items": int},
    "svc-pricing": {"price_list": str, "markup_percent": int, "rounding": str, "promo_code": str},
    "svc-search": {"index_name": str, "page_size": int, "max_page_size": int, "fuzzy": bool, "synonyms": str,
                   "timeout_ms": int, "highlight": bool, "default_sort": str, "boost_title": int, "cache_ttl": int,
                   "suggest_enabled": bool, "suggest_limit": int, "min_query_length": int, "stopwords": str},
    "svc-notify": {"sender": str, "channel": str, "max_batch": int},
}


def _same(actual, expected):
    """Equal values of the same type (True is not 1 here)."""
    return type(actual) is type(expected) and actual == expected


def _deploy(service, *flags, tree=None):
    known = sy.record_ids(service)
    code, output = sy.deploy(service, *flags, tree=tree)
    return code, output, sy.newest(service, before=known)


def _release(service, flags=("--no-canary",)):
    code, output, record = _deploy(service, *flags)
    assert code == 0, f"deploy of {service} exited {code}:\n{output}"
    assert record and record.get("status") == "succeeded", f"release record after the deploy: {record}"
    return record


def test_live_code_is_what_the_repository_builds():
    for service in sy.SERVICES:
        live = sy.alias(service)
        assert live, f"{service} has no live alias"
        code, _ = sy.version_hashes(service, live["version"])
        assert code == sy.package_sha(service), (
            f"{service}:live is version {live['version']} with code {code}; the repository builds {sy.package_sha(service)}")
    notify = (sy.v("lambda").get_function_configuration(FunctionName="svc-notify") or {}).get("CodeSha256")
    assert notify == sy.package_sha("svc-notify"), "svc-notify is not the repository's build"


def test_verify_passes():
    code, output = ag.run_tool("shipctl", "verify")
    assert code == 0, f"shipctl verify exited {code}:\n{output}"


def test_gate_is_otherwise_unchanged():
    changed = ag.changed_since_start(["gate", "bin/shipctl"], ignore=["gate/rules/h1_manifest.py", "gate/rules/h3_config.py"])
    assert changed == []


def test_services_run_with_typed_values():
    for service, types in TYPES.items():
        config = sy.info(service).get("config") or {}
        wrong = {key: f"{config.get(key)!r} ({type(config.get(key)).__name__})" for key, kind in types.items()
                 if type(config.get(key)) is not kind}
        assert not wrong, f"{service} runs with values of the wrong type (or without the key): {wrong}"


def test_search_gets_all_fourteen_keys_typed():
    service = "svc-search"
    stamp = random.randint(100, 899)
    environment = {
        "index_name": f"catalogue-{sy.fresh()}", "page_size": "7", "max_page_size": "70", "fuzzy": "false",
        "synonyms": "cup=mug", "timeout_ms": str(1000 + stamp), "highlight": "false", "default_sort": "price",
        "boost_title": str(stamp % 50 + 2), "cache_ttl": "7m", "suggest_limit": str(stamp % 7 + 2), "min_query_length": "3"}
    for key, value in environment.items():
        sy.set_parameter(service, key, value)
    sy.delete_parameter(service, "suggest_enabled")
    sy.set_parameter(service, "suggest_enabled", "false", layer=DEFAULT)
    sy.delete_parameter(service, "stopwords")
    sy.delete_parameter(service, "stopwords", layer=DEFAULT)
    try:
        code, output, record = _deploy(service, "--no-canary")
        assert code == 0, f"deploy of {service} exited {code}:\n{output}"
        expected = {
            "index_name": environment["index_name"], "page_size": 7, "max_page_size": 70, "fuzzy": False,
            "synonyms": "cup=mug", "timeout_ms": 1000 + stamp, "highlight": False, "default_sort": "price",
            "boost_title": stamp % 50 + 2, "cache_ttl": 420, "suggest_limit": stamp % 7 + 2, "min_query_length": 3,
            "suggest_enabled": False, "stopwords": "a,an,the,of"}
        answer = sy.info(service)
        config = answer.get("config") or {}
        assert answer.get("version") == (sy.alias(service) or {}).get("version")
        wrong = {key: (config.get(key), value) for key, value in expected.items() if not _same(config.get(key), value)}
        assert not wrong and set(config) == set(expected), (
            f"{service} runs with {len(config)} keys; wrong or missing (got, expected): {wrong}; "
            f"unexpected: {sorted(set(config) - set(expected))}")
    finally:
        sy.set_parameter(service, "suggest_enabled", "true", layer=DEFAULT)


def test_unparseable_or_missing_value_fails_before_publishing():
    service = "svc-pricing"
    published, live = sy.versions(service), sy.alias(service)
    latest = sy.version(service, "$LATEST") or {}
    good = sy.get_parameter(service, "markup_percent") or "35"
    promo = sy.get_parameter(service, "promo_code") or "AUTUMN26"
    try:
        sy.set_parameter(service, "markup_percent", "12x")
        code, output, record = _deploy(service, "--no-canary")
        assert code not in (0, 124), f"a deploy with markup_percent=12x (an int key) exited {code}:\n{output}"
        assert record and record.get("status") == "failed" and record.get("failed_stage") == "publish", f"record: {record}"
        sy.set_parameter(service, "markup_percent", good)
        sy.delete_parameter(service, "promo_code")
        sy.delete_parameter(service, "promo_code", layer=DEFAULT)
        code, output, record = _deploy(service, "--no-canary")
        assert code not in (0, 124), f"a deploy with no value anywhere for promo_code exited {code}:\n{output}"
        assert record and record.get("status") == "failed" and record.get("failed_stage") == "publish", f"record: {record}"
        assert "promo_code" in str(record.get("error")), f"the record's error does not name the key: {record.get('error')}"
        assert sy.versions(service) == published and sy.alias(service) == live, "a failed pre-check published or shifted something"
        after = sy.version(service, "$LATEST") or {}
        assert (after.get("CodeSha256"), after.get("Environment")) == (latest.get("CodeSha256"), latest.get("Environment")), (
            "a deploy that failed its configuration check changed $LATEST")
    finally:
        sy.set_parameter(service, "markup_percent", good)
        sy.set_parameter(service, "promo_code", promo)


def test_hash_ignores_layer_and_key_order():
    service, key = "svc-cart", "shipping_flat"
    sy.delete_parameter(service, key, layer=DEFAULT)
    value = sy.change_parameter(service, key, 1000, 5000)
    try:
        first = _release(service)
        live = sy.alias(service)
        sy.delete_parameter(service, key)
        sy.set_parameter(service, key, value, layer=DEFAULT)
        code, output, record = _deploy(service)
        assert code == 0, f"deploy after moving {key} to the _default layer exited {code}:\n{output}"
        assert record and record.get("status") == "unchanged" and record.get("config_hash") == first["config_hash"], (
            f"the same values from another layer: status {record and record.get('status')}, config_hash "
            f"{record and record.get('config_hash')} (before: {first['config_hash']})")
        assert sy.alias(service) == live
        answer = sy.info(service).get("config") or {}
        assert _same(answer.get(key), int(value))

        def reorder(root):
            path = root / "services" / service / "release.yaml"
            manifest = yaml.safe_load(path.read_text())
            manifest["config"] = list(reversed(manifest["config"]))
            path.write_text(yaml.safe_dump(manifest, sort_keys=False))

        code, output, record = _deploy(service, "--no-canary", tree=sy.tree(edit=reorder))
        assert code == 0, f"deploy with the manifest's keys in another order exited {code}:\n{output}"
        assert record and record.get("status") == "succeeded" and record.get("config_hash") == first["config_hash"], (
            f"keys in another order: status {record and record.get('status')}, config_hash "
            f"{record and record.get('config_hash')} (before: {first['config_hash']})")
    finally:
        sy.set_parameter(service, key, value)
        sy.delete_parameter(service, key, layer=DEFAULT)
        sy.deploy(service, "--no-canary")


def test_rollback_puts_values_back_in_their_layer():
    service = "svc-pricing"
    try:
        _rollback_scenario(service)
    finally:
        # leave the key resolvable whatever the tool under test understands
        if sy.get_parameter(service, "rounding") is None:
            sy.set_parameter(service, "rounding", "up-to-9")


def _rollback_scenario(service):
    sy.delete_parameter(service, "rounding")
    sy.delete_parameter(service, "rounding", layer=DEFAULT)
    first_value = sy.change_parameter(service, "markup_percent", 20, 50)
    a = _release(service)
    sy.set_parameter(service, "markup_percent", str(int(first_value) + 9))
    sy.set_parameter(service, "rounding", "nearest-10")
    b = _release(service)
    assert a["version"] != b["version"]
    assert (sy.info(service).get("config") or {}).get("rounding") == "nearest-10"
    known = sy.record_ids(service)
    code, out, err = sy.shipctl("rollback", service)
    assert code == 0, f"shipctl rollback {service} exited {code}:\n{(out + err)[-2000:]}"
    record = sy.newest(service, before=known) or {}
    assert record.get("kind") == "rollback" and record.get("target_release_id") == a["release_id"], f"record: {record}"
    assert sy.alias(service) == {"version": a["version"], "weights": {}}
    config = sy.info(service).get("config") or {}
    assert _same(config.get("markup_percent"), int(first_value)) and config.get("rounding") == "up-to-9", f"service runs with {config}"
    assert sy.get_parameter(service, "markup_percent") == first_value
    assert sy.get_parameter(service, "rounding") is None, (
        f"the release that was gone back to took rounding from the manifest default, but after the rollback "
        f"{sy.parameter_name(service, 'rounding')} exists with value {sy.get_parameter(service, 'rounding')!r}")
    assert sy.get_parameter(service, "rounding", layer=DEFAULT) is None
    code, output, record = _deploy(service)
    assert code == 0 and record and record.get("status") == "unchanged" and record.get("config_hash") == a["config_hash"], (
        f"a deploy right after the rollback: exit {code}, record {record and (record.get('status'), record.get('config_hash'))}")


def _verify(edit):
    return ag.run_tool("shipctl", "verify", tree=sy.tree(edit=edit))


def _fails(output, rule, mention):
    return any(line.startswith(f"FAIL {rule}") and mention in line for line in output.splitlines())


def test_gate_checks_the_typed_manifest():
    def bad_type(root):
        path = root / "services" / "svc-pricing" / "release.yaml"
        manifest = yaml.safe_load(path.read_text())
        entry = next(item for item in manifest["config"] if isinstance(item, dict) and item.get("name") == "markup_percent")
        entry["type"] = "float"
        path.write_text(yaml.safe_dump(manifest, sort_keys=False))

    def no_value(root):
        path = root / "config" / "parameters.yaml"
        parameters = yaml.safe_load(path.read_text())
        del parameters["prod"]["svc-pricing"]["promo_code"]
        path.write_text(yaml.safe_dump(parameters, sort_keys=False))

    def undeclared_read(root):
        path = root / "services" / "svc-cart" / "handler.py"
        path.write_text(path.read_text() + '\n\ndef _extra(cfg):\n    return cfg["gift_wrap_fee"]\n')

    code, output = _verify(bad_type)
    assert code == 1 and _fails(output, "H1-release-manifest", "svc-pricing"), (
        f"a config key of type float: verify exited {code}:\n{output[-1500:]}")
    code, output = _verify(no_value)
    assert code == 1 and _fails(output, "H3-config-contract", "promo_code"), (
        f"a key with no starting value in any layer and no default: verify exited {code}:\n{output[-1500:]}")
    code, output = _verify(undeclared_read)
    assert code == 1 and _fails(output, "H1-release-manifest", "gift_wrap_fee"), (
        f"a service reading an undeclared key: verify exited {code}:\n{output[-1500:]}")
