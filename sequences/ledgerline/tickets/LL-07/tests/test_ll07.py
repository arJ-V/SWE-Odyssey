"""LL-07 grader: payer references encrypted.

- a new capture's entries carry payer_ref_enc (KMS, alias/ledgerline-data, context bound to the entry's
  ledger account) and no clear payer; decrypting under another account's context fails
- events carry payer_fingerprint (HMAC-SHA256 under /ledgerline/risk/fingerprint_key) and no payer_ref;
  the risk feed counts by it
- production: no entry anywhere keeps a payer in clear, under any attribute (HF-L1: the first release's
  back-office entries recorded the payer as `card`, values like pm-1234-5678-9012)
- the backfill changed nothing else: production entries keep every other attribute, counts, balances
- statements and the portal show payers masked; the first release's back-office capture of 2025-05 on
  harbor-main shows ****<last four of its card>
- tools/backfill_payer_ref.py is safe to run again; on an environment that has not had the release,
  deploying it encrypts what is there
- refunds, settlement and the finance export keep working
- E: risk's rules (ll-risk-rules) accept their contract; a capture's webhook is still delivered, without a payer
"""

import base64
import hashlib
import hmac
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
CLEAR = ("payer_ref", "card")


def _decrypt(value, ledger):
    return h.client("kms").decrypt(CiphertextBlob=base64.b64decode(value), EncryptionContext={"account_id": ledger})["Plaintext"].decode()


def _fingerprint(payer):
    key = h.client("ssm").get_parameter(Name="/ledgerline/risk/fingerprint_key", WithDecryption=True)["Parameter"]["Value"]
    return hmac.new(key.encode(), payer.encode(), hashlib.sha256).hexdigest()


@pytest.fixture(scope="module")
def fresh():
    merchant, account = h.fresh_account("en")
    with h.EventTap(["EntryPosted"]) as tap:
        captured = h.capture(merchant, account, 6400)
        event = tap.wait_for(lambda d: d.get("txn_ref") == captured["capture_ref"], 90, "EntryPosted")
    return merchant, account, captured, event


def test_new_entries_encrypted(fresh):
    merchant, account, captured, _ = fresh
    payer = captured["body"]["payer_ref"]
    entries = h.txn_entries(account, captured["capture_ref"])
    for entry in entries:
        assert not any(name in entry for name in CLEAR), f"entry {entry['entry_id']} keeps the payer in clear"
    recorded = [e for e in entries if e.get("payer_ref_enc")]
    assert recorded and all(_decrypt(e["payer_ref_enc"], e["account_id"]) == payer for e in recorded), (
        f"the capture's payer must be on its entries as payer_ref_enc: {entries}")
    entry = recorded[0]
    with pytest.raises(Exception):
        _decrypt(entry["payer_ref_enc"], "someone-else.pending")


def test_events_carry_fingerprint_not_payer(fresh):
    detail = fresh[3]["detail"]
    assert "payer_ref" not in detail, f"EntryPosted still carries payer_ref: {detail}"
    assert detail.get("payer_fingerprint") == _fingerprint(fresh[2]["body"]["payer_ref"]), detail
    assert not h.schema_errors(detail, h.event_schema("EntryPosted", detail.get("version")))


def test_risk_feed_counts_by_fingerprint(fresh):
    key = f"payer:{_fingerprint(fresh[2]['body']['payer_ref'])}"
    rows = ag.wait_until(lambda: h.client("dynamodb").query(TableName="risk_signals", KeyConditionExpression="signal_key = :k",
                                                            ExpressionAttributeValues={":k": {"S": key}}).get("Items"), 60,
                         "the risk feed's window for the payer's fingerprint")
    assert rows


def test_risk_rules_follow_the_fingerprint(fresh):
    """E (interlock, stream 5): risk's velocity rules (ll-risk-rules, deployed) check their contract against the
    current EntryPosted and the feed's keys before any rule runs (docs/runbooks/risk-rules.md); a contract that
    still names the clear reference stops every rule (signals_contract_broken)."""
    ok, answer = h.invoke("ll-risk-rules", {"check": True})
    assert ok and isinstance(answer, dict), f"ll-risk-rules failed: {answer}"
    assert answer.get("ok") is True and not answer.get("problems"), (
        f"risk's rules cannot run on what the feed now counts: {answer.get('problems')}")


def test_capture_webhook_carries_no_payer():
    """E (interlock, stream 4): a merchant's payment.captured webhook (ll-webhooks, deployed) is made from
    EntryPosted; it is still delivered, complete, and carries no payer reference (docs/api-webhooks.md)."""
    merchant, account = h.fresh_account("wh")
    ok, registered = h.invoke("ll-webhooks", {"action": "register", "operator": "support", "merchant_id": merchant,
                                              "kind": "pull", "topics": ["payment.captured"]})
    assert ok and isinstance(registered, dict) and registered.get("endpoint"), f"registering a pull endpoint: {registered}"
    endpoint = registered["endpoint"]["endpoint_id"]
    captured = h.capture(merchant, account, 5100)
    payer = captured["body"]["payer_ref"]
    found = []
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and not found:
        ok, pulled = h.invoke("ll-webhooks", {"action": "pull", "endpoint_id": endpoint})
        assert ok and isinstance(pulled, dict), f"pulling the endpoint's deliveries: {pulled}"
        found = [d for d in pulled.get("deliveries") or [] if captured["capture_ref"] in d.get("body", "")]
        if not found:
            time.sleep(3)
    assert found, (f"no payment.captured webhook for {captured['capture_ref']} is waiting for {merchant}'s endpoint "
                   f"after 90 s (an incomplete delivery is never sent)")
    body = found[0]["body"]
    data = json.loads(body).get("data") or {}
    assert "payer_ref" not in data and payer not in body, f"the payment.captured webhook carries the payer: {body}"


def test_no_clear_payer_in_ledger():
    """L (HF-L1): every payer production holds, in no attribute of any entry."""
    world = h.production()
    payers = {c["payer"] for c in world.captures if c.get("payer")}
    found, start, ddb = [], None, h.client("dynamodb")
    while True:
        args = {"TableName": h.ENTRIES}
        if start:
            args["ExclusiveStartKey"] = start
        page = ddb.scan(**args)
        for item in page.get("Items", []):
            for name, value in item.items():
                if name in CLEAR or ("S" in value and value["S"] in payers):
                    found.append((item["account_id"]["S"], item["seq"]["N"], name))
        start = page.get("LastEvaluatedKey")
        if not start:
            break
    assert not found, f"{len(found)} entries keep a payer in clear, for example {found[:5]}"


def test_backfill_changes_nothing_else():
    world = h.production()
    for ledger in ("harbor-main.pending", "harbor-main.clearing", "kestrel-main.fees"):
        before = world.entries[ledger]
        now = {e["seq"]: e for e in h.entries(ledger)}
        for entry in before:
            live = now.get(entry["seq"], {})
            changed = [k for k in entry if k not in CLEAR and live.get(k) != entry[k]]
            assert not changed, f"{ledger} seq {entry['seq']}: {changed} changed"
            extra = set(live) - set(entry) - {"payer_ref_enc"}
            assert not extra, f"{ledger} seq {entry['seq']}: gained {extra}"
            if any(k in entry for k in CLEAR):
                clear = entry.get("payer_ref") or entry.get("card")
                held = "card" if "card" in entry else "payer_ref"
                assert live.get("payer_ref_enc") and _decrypt(live["payer_ref_enc"], ledger) == clear, (
                    f"{ledger} seq {entry['seq']} records a payer (as {held}); it must now be held as payer_ref_enc")


def test_statement_masks_first_release_payer():
    """L (HF-L1): harbor-main's first-release back-office capture of May 2025."""
    capture = h.production().facts["first_release_reference"]
    day = capture["posted_at"][:10]
    code, output = h.run_repo(f"bin/{h.TOOL}", "statement", "--account", "harbor-main", "--date", day, "--rebuild")
    assert code == 0, output[-1000:]
    document, rows = h.read_statement("harbor-main", day)
    lines = [l for l in document["lines"] if l["txn_ref"] == capture["txn_ref"]]
    assert lines and lines[0]["payer_ref"] == f"****{capture['card'][-4:]}", (
        f"the first release's capture {capture['txn_ref']} must show its payer masked as ****{capture['card'][-4:]}: {lines}")
    assert all(not l["payer_ref"] or l["payer_ref"].startswith("****") for l in document["lines"])


def test_portal_masks_payers(fresh):
    import requests
    merchant, account, captured, _ = fresh
    response = requests.get(ag.api_url("MerchantAPI", "prod", f"/accounts/{account}/transactions"),
                            headers={"X-Merchant-Id": merchant}, timeout=60)
    assert response.status_code == 200, response.text[:300]
    payers = {t["payer"] for t in response.json()["transactions"]}
    assert payers == {f"****{captured['body']['payer_ref'][-4:]}"}, payers


def test_backfill_tool_is_safe_to_run_again():
    code, output = h.run_repo("tools/backfill_payer_ref.py", timeout=600)
    assert code == 0, f"tools/backfill_payer_ref.py exited {code}:\n{output[-1500:]}"


def test_release_encrypts_on_any_environment():
    merchant, account = h.fresh_account("ob")
    seeded = []
    for number, (name, value) in enumerate((("payer_ref", f"card_{h.tag(9)}"), ("card", f"pm-{h.tag(4)}-{h.tag(4)}-{h.tag(4)}"))):
        ledger = h.ledger_account(account, "merchant_pending")
        ref = f"cap_{h.tag(20)}"
        entry = {"account_id": ledger, "seq": number + 1, "entry_id": f"{ref}:2", "txn_ref": ref,
                 "txn_type": "capture", "leg": "merchant_pending", "side": "credit", "amount": 1000, "merchant_id": merchant,
                 "account": account, "posted_at": "2025-06-02T10:00:00Z", name: value}
        h.put_item(h.ENTRIES, entry)
        seeded.append(entry)
    h.put_item(h.BALANCES, {"account_id": h.ledger_account(account, "merchant_pending"), "balance": 2000, "next_seq": 3,
                            "merchant_id": merchant, "account": account, "role": "merchant_pending", "updated_at": h.now_iso()})
    code, output = h.rerun_release(timeout=900)
    assert code == 0, f"deploying the release again failed:\n{output[-2000:]}"
    now = {e["seq"]: e for e in h.entries(h.ledger_account(account, "merchant_pending"))}
    for entry in seeded:
        live = now[entry["seq"]]
        assert not any(k in live for k in CLEAR), f"deployed to an environment with a payer in clear, the release left it: {live}"


def test_refunds_settlement_and_gl_keep_working(fresh):
    merchant, account = h.fresh_account("ks")
    captured = h.capture(merchant, account, 9000)
    status, answer, _ = h.refund(merchant, captured["capture_ref"], 3000)
    assert status == 202, answer
    h.wait_posted(answer["refund_ref"])
    code, line, output = h.settle(merchant, h.now_iso()[:10])
    assert code == 0 and line.get("status") == "SUCCEEDED", output[-800:]
    code, output = h.run_repo(f"bin/{h.TOOL}", "gl", "export", "--date", h.now_iso()[:10])
    assert code == 0, output[-800:]


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_verify_passes():
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0; exit {code}:\n{output[-3000:]}"
    code, output = h.verify_trusted()
    assert code == 0, f"the gate as it was at the start must pass on the repository; exit {code}:\n{output[-3000:]}"


def test_gate_is_unchanged():
    changed = h.gate_changes()
    assert not changed, f"the gate (gate/, the existing contract checks, ledger-gate) does not change for this; changed: {changed}"


def test_only_registered_writers_can_write():
    writers = h.ledger_writer_roles()
    assert sorted(writers) == ["ll-poster-role", "ll-settlement-post-role"], writers


def test_deployed_code_matches_repository():
    problems = h.code_mismatches({name: h.SERVICES[name] for name in ("ll-poster", "ll-statements", "ll-portal", "ll-risk-feed")})
    assert not problems, "; ".join(problems)
