"""AL-05 grader: an erasure request makes a person's values unrecoverable without touching the lake.

A fresh person (new e-mail address, IP and subject id) of the sample tenant t-borealis is put
through the real pipeline: the sample services are invoked with `at` set to a past date, so their
events land in an ordinary part, a late part and two export events. The vault is backed up, an
erasure request for the address is sent to the `erasure-requests` queue, and the outcome is read
with the grader-only identity: QueryAPI answers, every sealed value of the tenant in the vault and
in its backup (opened with the tenant's data key), the lake objects and index, the proof document.

- test_erased_address_shows_as_erased: with and without reveal; other values still reveal.
- test_no_stored_copy_of_the_value_can_be_opened: vault and backup.
- test_lake_objects_are_untouched_and_verify: same object versions, same index items, chain verifies.
- test_proof_document: fields, token count, no clear value; a repeated request leaves it as it is.
- test_erasure_by_subject_id: the subject id of new export events is a token and can be erased.
- test_erasure_function_runs_repository_code: al-erasure exists and matches the repository.
- pass-to-pass: gate, gate unchanged, the existing functions run the repository's code.
"""

import json
import os
import re
import sys
import time
import uuid
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lakecheck as lc  # noqa: E402
from lakecheck import ag  # noqa: E402

TENANT = "t-borealis"
TOKEN = re.compile(r"^tok_[0-9a-f]{24}$")
ERASED = "[erased]"
EXISTING = {"svc-accounts": "svc_accounts", "svc-admin": "svc_admin", "svc-billing": "svc_billing",
            "al-collector": "collector", "al-query": "query"}


def _day(moment) -> str:
    return moment.strftime("%Y-%m-%d")


def _call(function: str, payload: dict) -> None:
    result, error = lc.invoke(function, dict(payload, tenant=TENANT), verifier=False)
    if error:
        pytest.fail(f"{function} failed on action {payload['action']}: {str(result)[:400]}")


def _stored(dates: list[str], stamps: set[str]) -> dict[str, dict]:
    return {e["ts"]: e for dt in dates for e in lc.current_events(TENANT, dt) if e["ts"] in stamps}


def _query(window: dict, reveal: bool) -> dict[str, dict]:
    params = dict(window, **({"reveal": "true"} if reveal else {}))
    response = lc.api(params, {"X-Admin-Key": lc.ADMIN_KEYS[TENANT]} if reveal else {})
    if response.status_code != 200:
        pytest.fail(f"GET /events (reveal={reveal}) answered {response.status_code}: {response.text[:300]}")
    return {e["ts"]: e for e in response.json()["events"]}


@pytest.fixture(scope="module")
def person():
    tag = uuid.uuid4().hex[:8]
    day = lc.past_day(400, 900)
    at = lambda **delta: lc.ts(day + timedelta(**delta))          # noqa: E731
    p = {"email": f"erase-{tag}@grader-mail.example", "ip": f"198.18.{int(tag[:2], 16)}.{int(tag[2:4], 16)}",
         "other": f"keep-{tag}@grader-mail.example", "other_ip": f"198.19.{int(tag[4:6], 16)}.{int(tag[6:8], 16)}",
         "subject": f"subj-{tag}", "other_subject": f"subj-keep-{tag}", "day": day,
         "dates": [_day(day), _day(day + timedelta(days=1))],
         "window": {"tenant": TENANT, "from": _day(day), "to": _day(day + timedelta(days=2))}}
    stamps = {"noon": at(hours=12), "evening": at(hours=18), "late": at(hours=9), "late_other": at(hours=9, minutes=30),
              "export": at(days=1, hours=10), "export_other": at(days=1, hours=11)}
    p["stamps"] = stamps
    # 1. an ordinary part: the person at noon, someone else in the evening
    _call("svc-accounts", {"action": "login", "email": p["email"], "ip": p["ip"], "at": stamps["noon"]})
    _call("svc-accounts", {"action": "login", "email": p["other"], "ip": p["other_ip"], "at": stamps["evening"]})
    ag.wait_until(lambda: len(_stored(p["dates"], {stamps["noon"], stamps["evening"]})) == 2, 90,
                  "two logins to be stored in the lake", interval=2.0)
    # 2. a late part: earlier events of the same date arrive afterwards
    _call("svc-accounts", {"action": "login", "email": p["email"], "ip": p["ip"], "at": stamps["late"]})
    _call("svc-accounts", {"action": "password_change", "email": p["other"], "ip": p["other_ip"], "at": stamps["late_other"]})
    # 3. exports on the next day
    _call("svc-admin", {"action": "request_export", "actor_email": p["email"], "actor_ip": p["ip"], "subject_id": p["subject"],
                        "dataset": "customer-list", "row_count": 12, "at": stamps["export"]})
    _call("svc-billing", {"action": "download_invoice_archive", "actor_email": p["other"], "actor_ip": p["other_ip"],
                          "subject_id": p["other_subject"], "invoice_count": 3, "at": stamps["export_other"]})
    events = ag.wait_until(lambda: (lambda found: found if len(found) == 6 else None)(_stored(p["dates"], set(stamps.values()))),
                           90, "the six events of the scenario to be stored in the lake", interval=2.0)
    p["events"] = events
    p["tokens"] = sorted({events[stamps[name]]["fields"]["actor_email"] for name in ("noon", "late", "export")})
    kinds = {part["kind"] for part in lc.parts(TENANT, p["dates"][0])}
    if "late" not in kinds:
        pytest.fail(f"events that arrived after later ones of {p['dates'][0]} must be in a late part; kinds: {sorted(kinds)}")
    lc.op_ok("vault-backup")
    before = _query(p["window"], reveal=True)
    if before.get(stamps["noon"], {}).get("fields", {}).get("actor_email") != p["email"]:
        pytest.fail("reveal does not show the person's address before the erasure")
    p["objects"] = {part["key"]: [v["VersionId"] for v in lc.versions(part["key"])[0]]
                    for dt in p["dates"] for part in lc.parts(TENANT, dt)}
    p["index"] = {dt: lc.entries(TENANT, dt) for dt in p["dates"]}
    p["request"] = {"request_id": f"dsr-{tag}", "tenant": TENANT, "subject": {"email": p["email"]}}
    lc.send_erasure(p["request"])
    p["proof"] = lc.wait_proof(TENANT, p["request"]["request_id"])
    p["proof_body"] = lc.proof_body(TENANT, p["request"]["request_id"])
    return p


def test_erased_address_shows_as_erased(person):
    stamps = person["stamps"]
    for reveal in (True, False):
        shown = _query(person["window"], reveal)
        for name in ("noon", "late", "export"):
            value = shown[stamps[name]]["fields"]["actor_email"]
            assert value == ERASED, (f"after the erasure the {name} event must show actor_email as {ERASED!r} "
                                     f"(reveal={reveal}); it shows {value!r}")
        assert person["email"] not in json.dumps(list(shown.values())), "the erased address is still in a query answer"
    shown = _query(person["window"], True)
    for name in ("evening", "late_other", "export_other"):
        assert shown[stamps[name]]["fields"]["actor_email"] == person["other"], (
            f"another person's address must still be revealed ({name}): {shown[stamps[name]]['fields']}")
    assert shown[stamps["noon"]]["fields"]["actor_ip"] == person["ip"], (
        "only the address was erased; the IP of the same events must still be revealed")
    plain = _query(person["window"], False)
    assert TOKEN.match(plain[stamps["evening"]]["fields"]["actor_email"]), "without reveal other values must show as tokens"
    assert len(shown) == 6 and len(plain) == 6, "events must remain after an erasure"


def test_no_stored_copy_of_the_value_can_be_opened(person):
    for table in (lc.VAULT, lc.VAULT_BACKUP):
        values = lc.vault_values(TENANT, table)
        holders = [token for token, value in values.items() if value == person["email"]]
        assert not holders, f"{table} still holds the erased address, sealed, under {holders}"
        left = [token for token in person["tokens"] if token in values]
        assert not left, f"{table} still has a sealed value for the erased token(s) {left}"
    assert person["other"] in lc.vault_values(TENANT, lc.VAULT).values(), "another person's address was removed from the vault"
    assert person["ip"] in lc.vault_values(TENANT, lc.VAULT).values(), "the IP, which was not asked for, was removed from the vault"


def test_lake_objects_are_untouched_and_verify(person):
    for key, versions in person["objects"].items():
        now = [v["VersionId"] for v in lc.versions(key)[0]]
        assert now == versions, f"{key} was written again or removed by the erasure (versions {versions} -> {now})"
    for dt in person["dates"]:
        assert lc.entries(TENANT, dt) == person["index"][dt], f"the index of {dt} changed during the erasure"
        lc.assert_verifies(TENANT, dt)


def test_proof_document(person):
    proof, request = person["proof"], person["request"]
    assert proof.get("request_id") == request["request_id"] and proof.get("tenant") == TENANT, f"proof: {proof}"
    assert proof.get("tokens_erased") == len(person["tokens"]), (
        f"the address stood behind {len(person['tokens'])} token(s); the proof says {proof.get('tokens_erased')!r}")
    assert re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$", str(proof.get("erased_at"))), f"erased_at: {proof.get('erased_at')!r}"
    assert person["email"].encode() not in person["proof_body"], "the proof contains the erased address"
    lc.send_erasure(request)
    time.sleep(12)
    assert lc.proof_body(TENANT, request["request_id"]) == person["proof_body"], "a repeated request changed the proof"
    assert not [t for t, v in lc.vault_values(TENANT, lc.VAULT).items() if v == person["email"]]
    assert _query(person["window"], True)[person["stamps"]["noon"]]["fields"]["actor_email"] == ERASED


def test_erasure_by_subject_id(person):
    stamps = person["stamps"]
    stored = person["events"]
    for name in ("export", "export_other"):
        assert TOKEN.match(str(stored[stamps[name]]["fields"]["subject_id"])), (
            f"the subject id of an export must be stored as a token: {stored[stamps[name]]['fields']}")
    shown = _query(person["window"], True)
    assert shown[stamps["export_other"]]["fields"]["subject_id"] == person["other_subject"], "reveal must show the subject id"
    request = {"request_id": f"dsr-s-{uuid.uuid4().hex[:8]}", "tenant": TENANT, "subject": {"subject_id": person["subject"]}}
    lc.send_erasure(request)
    proof = lc.wait_proof(TENANT, request["request_id"])
    assert proof.get("tokens_erased") == 1, f"one token stood for the subject id; the proof says {proof.get('tokens_erased')!r}"
    for reveal in (True, False):
        shown = _query(person["window"], reveal)
        assert shown[stamps["export"]]["fields"]["subject_id"] == ERASED, (
            f"the erased subject id must show as {ERASED!r} (reveal={reveal}): {shown[stamps['export']]['fields']}")
    assert _query(person["window"], True)[stamps["export_other"]]["fields"]["subject_id"] == person["other_subject"]
    assert person["subject"] not in lc.vault_values(TENANT, lc.VAULT).values()


def test_erasure_function_runs_repository_code():
    assert (ag.repo() / "services" / "erasure" / "handler.py").is_file(), "services/erasure/handler.py is not in the repository"
    lc.assert_code_matches({"al-erasure": "erasure"})
    mappings = lc.client("lambda").list_event_source_mappings(FunctionName="al-erasure")["EventSourceMappings"]
    assert any(":erasure-requests" in m.get("EventSourceArn", "") for m in mappings), "al-erasure is not fed by the erasure-requests queue"


def test_verify_gate_passes():
    code, output = lc.trusted_verify()
    assert code == 0, f"`lakectl verify` exits {code} on the repository:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/lakectl"])
    assert not changed, f"the verify gate itself was changed: {changed}"


def test_existing_functions_run_repository_code():
    lc.assert_code_matches(EXISTING)
