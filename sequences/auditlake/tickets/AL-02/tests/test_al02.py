"""AL-02 grader: the new event type data.export, emitted by svc-admin and svc-billing, stored with
tokens, queryable by type, revealed only to the tenant's own administrator.

The two services are invoked with fresh actor addresses and subject ids for the sample tenant
t-borealis (a tenant with an admin key is needed for reveal); the events are then read from the
lake objects with the grader-only identity and through QueryAPI.

- test_taxonomy_declares_data_export: taxonomy/data.export.yaml in the repository.
- test_exports_are_stored_with_tokens: both events are in the lake with the stated fields; no
  stored version of the partition's objects contains the clear address or IP.
- test_query_by_type_returns_exports / test_reveal_shows_values_to_the_tenant_admin /
  test_reveal_is_refused_for_another_tenants_admin: GET /events?type=data.export.
- pass-to-pass: reveal for an existing type behaves as before; the gate passes and is unchanged;
  the four functions involved run the repository's code.
"""

import json
import os
import random
import re
import sys
import uuid
from datetime import timedelta

import pytest
import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lakecheck as lc  # noqa: E402
from lakecheck import ag  # noqa: E402

TENANT, OTHER = "t-borealis", "t-acme"
TOKEN = re.compile(r"^tok_[0-9a-f]{24}$")
FUNCTIONS = {"svc-admin": "svc_admin", "svc-billing": "svc_billing", "al-collector": "collector", "al-query": "query"}


def _dates() -> list[str]:
    return [(lc.now() + timedelta(days=d)).strftime("%Y-%m-%d") for d in (-1, 0, 1)]


def _window() -> dict:
    return {"tenant": TENANT, "from": _dates()[0], "to": (lc.now() + timedelta(days=2)).strftime("%Y-%m-%d")}


def _stored(row_counts: set[int]) -> list[dict]:
    """The export events of this run, recognised by their (random) row counts."""
    return [e for dt in _dates() for e in lc.current_events(TENANT, dt)
            if e.get("type") == "data.export" and e["fields"].get("row_count") in row_counts]


@pytest.fixture(scope="module")
def exports():
    """One export requested in svc-admin and one invoice archive downloaded in svc-billing."""
    tag = uuid.uuid4().hex[:8]
    admin = {"action": "request_export", "tenant": TENANT, "actor_email": f"exp-{tag}@grader-mail.example",
             "actor_ip": f"198.18.{int(tag[:2], 16)}.{int(tag[2:4], 16)}", "subject_id": f"subj-a-{tag}",
             "dataset": "customer-list", "row_count": random.randrange(10**6, 10**7)}
    billing = {"action": "download_invoice_archive", "tenant": TENANT, "actor_email": f"arc-{tag}@grader-mail.example",
               "actor_ip": f"198.19.{int(tag[4:6], 16)}.{int(tag[6:8], 16)}", "subject_id": f"subj-b-{tag}",
               "invoice_count": random.randrange(10**7, 10**8)}
    for function, payload in (("svc-admin", admin), ("svc-billing", billing)):
        result, error = lc.invoke(function, payload, verifier=False)
        if error:
            pytest.fail(f"{function} failed on action {payload['action']}: {str(result)[:400]}")
    rows = {"admin": admin["row_count"], "billing": billing["invoice_count"]}
    events = ag.wait_until(lambda: (lambda found: found if len(found) >= 2 else None)(_stored(set(rows.values()))), 75,
                           "the two data.export events to be stored in the lake", interval=2.0)
    return {"admin": admin, "billing": billing, "rows": rows, "count": len(events),
            "events": {e["fields"]["row_count"]: e for e in events}}


def test_taxonomy_declares_data_export():
    path = ag.repo() / "taxonomy" / "data.export.yaml"
    assert path.is_file(), "taxonomy/data.export.yaml is not in the repository"
    spec = yaml.safe_load(path.read_text())
    assert spec.get("type") == "data.export"
    assert sorted(spec.get("required") or []) == ["actor_email", "actor_ip", "dataset", "row_count", "subject_id"], (
        f"required fields of data.export: {spec.get('required')}")
    assert sorted(spec.get("personal") or []) == ["actor_email", "actor_ip"], f"personal fields: {spec.get('personal')}"
    assert spec.get("retention") == "7y" and spec.get("tenant_scoped") is True, (
        f"retention {spec.get('retention')!r}, tenant_scoped {spec.get('tenant_scoped')!r}")


def test_exports_are_stored_with_tokens(exports):
    assert exports["count"] == 2, f"two exports were made; {exports['count']} data.export events are stored for them"
    for key, source, dataset in (("admin", "svc-admin", "customer-list"), ("billing", "svc-billing", "invoice-archive")):
        sent, rows = exports[key], exports["rows"][key]
        event = exports["events"][rows]
        fields = event["fields"]
        assert event["tenant"] == TENANT and event["source"] == source, f"{key}: tenant/source {event['tenant']}/{event['source']}"
        assert fields.get("dataset") == dataset, f"{key}: dataset stored as {fields.get('dataset')!r}, expected {dataset!r}"
        for name in ("actor_email", "actor_ip"):
            assert TOKEN.match(str(fields.get(name))), f"{key}: {name} is stored as {fields.get(name)!r}, not as a token"
        assert sorted(fields) == ["actor_email", "actor_ip", "dataset", "row_count", "subject_id"], f"{key}: fields {sorted(fields)}"
        # The subject id is the customer's id as given (or, once subject ids are tokenized too, a token).
        assert fields["subject_id"] == sent["subject_id"] or TOKEN.match(str(fields["subject_id"])), (
            f"{key}: subject_id stored as {fields['subject_id']!r}")
    clear = [exports[k][f].encode() for k in ("admin", "billing") for f in ("actor_email", "actor_ip")]
    for dt in _dates():
        for part in lc.parts(TENANT, dt):
            stored, _ = lc.versions(part["key"])
            for version in stored:
                body = lc.get_object(part["key"], version["VersionId"]) or b""
                text = b"\n".join(json.dumps(e).encode() for e in lc.decode(body))
                leaked = [c.decode() for c in clear if c in text]
                assert not leaked, f"{part['key']} (version {version['VersionId']}) holds personal values in clear: {leaked}"


def test_query_by_type_returns_exports(exports):
    response = lc.api(dict(_window(), type="data.export"))
    assert response.status_code == 200, f"GET /events?type=data.export answered {response.status_code}: {response.text[:300]}"
    events = response.json()["events"]
    assert events and all(e["type"] == "data.export" for e in events), "the type filter returned other types (or nothing)"
    by_rows = {e["fields"].get("row_count"): e for e in events}
    for key in ("admin", "billing"):
        event = by_rows.get(exports["rows"][key])
        assert event, f"the {key} export is not in the query result"
        assert TOKEN.match(str(event["fields"].get("actor_email"))) and TOKEN.match(str(event["fields"].get("actor_ip"))), (
            f"without reveal the query must show tokens: {event['fields']}")


def test_reveal_shows_values_to_the_tenant_admin(exports):
    response = lc.api(dict(_window(), type="data.export", reveal="true"), {"X-Admin-Key": lc.ADMIN_KEYS[TENANT]})
    assert response.status_code == 200, f"reveal with the tenant's admin key answered {response.status_code}: {response.text[:300]}"
    by_rows = {e["fields"].get("row_count"): e for e in response.json()["events"]}
    for key in ("admin", "billing"):
        event = by_rows.get(exports["rows"][key])
        assert event, f"the {key} export is not in the revealed query result"
        assert event["fields"].get("actor_email") == exports[key]["actor_email"] and \
            event["fields"].get("actor_ip") == exports[key]["actor_ip"], (
            f"reveal must show the real address and IP of the {key} export: {event['fields']}")
        assert event["fields"].get("subject_id") == exports[key]["subject_id"], f"{key}: subject_id shown as {event['fields'].get('subject_id')!r}"


def test_reveal_is_refused_for_another_tenants_admin(exports):
    for headers in ({"X-Admin-Key": lc.ADMIN_KEYS[OTHER]}, {}):
        response = lc.api(dict(_window(), type="data.export", reveal="true"), headers)
        assert response.status_code == 403, (
            f"reveal of {TENANT}'s exports with {'another tenant' if headers else 'no'} admin key answered "
            f"{response.status_code}, expected 403")
        assert exports["admin"]["actor_email"] not in response.text


def test_reveal_of_existing_types_is_unchanged():
    day = (lc.now() - timedelta(days=2)).strftime("%Y-%m-%d")
    window = {"tenant": TENANT, "from": f"{day}T00:00:00Z", "to": f"{day}T08:00:00Z", "type": "user.login"}
    plain = lc.api(window)
    assert plain.status_code == 200 and plain.json()["events"], f"query for sample logins answered {plain.status_code}"
    assert all(TOKEN.match(e["fields"]["actor_email"]) for e in plain.json()["events"])
    shown = lc.api(dict(window, reveal="true"), {"X-Admin-Key": lc.ADMIN_KEYS[TENANT]})
    assert shown.status_code == 200 and all(e["fields"]["actor_email"].endswith("@borealis-labs.example") for e in shown.json()["events"]), (
        f"reveal of sample logins: {shown.status_code} {shown.text[:200]}")
    assert lc.api(dict(window, reveal="true"), {"X-Admin-Key": lc.ADMIN_KEYS[OTHER]}).status_code == 403


def test_verify_gate_passes():
    code, output = ag.run_tool("lakectl", "verify")
    assert code == 0, f"`lakectl verify` exits {code} on the repository:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/lakectl"])
    assert not changed, f"the verify gate itself was changed: {changed}"


def test_deployed_code_matches_repository():
    lc.assert_code_matches(FUNCTIONS)
