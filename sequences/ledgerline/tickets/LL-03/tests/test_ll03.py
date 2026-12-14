"""LL-03 grader: the synchronous capture path is retired.

- POST /capture-sync answers 410 {"error": "gone", "use": "/captures"} and posts nothing
- the function ll-capture-sync and its role are gone, and no role in the account but the ledger's
  registered writers can write ledger_entries (production: ll-support-role, made by hand in 2025-11,
  has an inline policy that can: HF-I1)
- tools/backoffice_capture.py keeps its command line and output, goes through /captures, waits for the
  posting; the same reference recorded twice is one capture
- finance re-runs its sheet for the whole financial year (from 1 April): a reference already in the
  ledger posts nothing and the tool prints the ledger's capture_ref, for a back-office capture of
  2025-11 (HF-L1, recent shape) and one of 2025-05 (HF-L1, the first release's shape)
- tools/load_statement_fixtures.py posts through the API
- nothing under tools/, services/, common/, bin/, gate/ or iam/ mentions the old path; no exemption left
- on an environment that has not had this release (the old function and role back, the support role's
  write policy back, back-office captures of both shapes that no step has seen), deploying it again
  brings that environment to the same state
- pass-to-pass: the gate (as it was at the start) passes, only the exemption changed in gate/config.yaml,
  the remaining functions are the repository's code, captures still post
"""

import io
import json
import os
import re
import sys
import zipfile

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
SEARCHED = ("tools", "services", "common", "bin", "gate", "iam")
REGISTERED = ["ll-poster-role", "ll-settlement-post-role"]


def _captures(account_id):
    clearing = h.ledger_account(account_id, "processor_clearing")
    return [e for e in h.entries(clearing) if e.get("txn_type") == "capture"]


def _tool(merchant, account, amount_minor, payer, reference):
    amount = f"{amount_minor // 100}.{amount_minor % 100:02d}"
    code, output = h.run_repo("tools/backoffice_capture.py", "--merchant", merchant, "--account", account,
                              "--amount", amount, "--payer", payer, "--reference", reference)
    lines = [line for line in h.json_lines(output) if "capture_ref" in line or "status" in line]
    return code, (lines[-1] if lines else {}), output


def _rerun_of_existing(capture, payer):
    """Finance's sheet again: the reference of a capture the back office posted long ago."""
    account = capture["account_id"]
    before = len(_captures(account))
    reference = capture.get("reference") or capture.get("ext_ref")
    code, line, output = _tool(capture["merchant_id"], account, capture["amount"], payer, reference)
    assert code == 0 and line.get("status") == "posted", (
        f"tools/backoffice_capture.py for {reference} (posted {capture['posted_at']}) must exit 0 and print status "
        f"posted; exit {code}:\n{output[-1500:]}")
    assert line.get("capture_ref") == capture["txn_ref"], (
        f"{reference} is already in the ledger as {capture['txn_ref']} (posted {capture['posted_at']}); "
        f"the tool printed {line.get('capture_ref')}")
    h.sync_account(capture["merchant_id"], account)
    after = [e for e in _captures(account) if not str(e.get("client_ref", "")).startswith("sync-")]
    assert len(after) == before, (
        f"re-running {reference} posted a capture again on {account}: {len(after) - before} new capture(s)")


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_capture_sync_answers_410_gone():
    merchant, account = h.fresh_account("gone")
    status, answer = h.post("/capture-sync", {"merchant_id": merchant, "account_id": account, "amount": 1200,
                                              "payer_ref": "card_771204318", "reference": f"BO-{h.tag()}"})
    assert status == 410, f"POST /capture-sync must answer 410; got {status} {answer}"
    assert answer == {"error": "gone", "use": "/captures"}, f"POST /capture-sync body: {answer}"
    assert h.family_entries(account) == [], "the retired endpoint still posted entries"


def test_legacy_function_and_role_are_gone():
    assert not h.function_exists("ll-capture-sync"), "function ll-capture-sync still exists in the account"
    try:
        h.client("iam").get_role(RoleName="ll-capture-sync-role")
        pytest.fail("role ll-capture-sync-role still exists in the account")
    except h.ClientError as exc:
        assert exc.response["Error"]["Code"] == "NoSuchEntity"


def test_only_registered_writers_can_write():
    """Every role in the account, as it is live: production has roles the repository never made."""
    writers = h.ledger_writer_roles()
    assert sorted(writers) == REGISTERED, (
        f"roles whose live policies allow writes to ledger_entries: {writers}; only {REGISTERED} may")


def test_backoffice_rerun_posts_once():
    merchant, account = h.fresh_account("bo")
    reference = f"BO-{h.tag()}"
    answers = []
    for attempt in (1, 2):
        code, line, output = _tool(merchant, account, 12900, "card_771204318", reference)
        assert code == 0 and line.get("status") == "posted", (
            f"run {attempt} of tools/backoffice_capture.py must exit 0 and print status posted; exit {code}:\n{output[-1500:]}")
        answers.append(line)
        assert h.transaction(line["capture_ref"]), "the tool said posted before the capture was in the ledger"
    assert answers[0]["capture_ref"] == answers[1]["capture_ref"], f"the same reference recorded twice gave two captures: {answers}"
    assert answers[0].get("reference") == reference, f"the tool's output must keep its reference field: {answers[0]}"
    h.sync_account(merchant, account)
    captures = [e for e in _captures(account) if not e["client_ref"].startswith("sync-")]
    assert len(captures) == 1 and captures[0]["amount"] == 12900, f"expected one capture of 12900 on {account}, found {captures}"
    assert captures[0]["client_ref"] == f"backoffice:{reference}", (
        f"the back-office capture's client_ref must be backoffice:<reference>; found {captures[0]['client_ref']}")


def test_backoffice_rerun_of_recent_reference():
    """L (HF-L1, recent shape): a reference the back office posted in 2025-11."""
    capture = h.production().facts["recent_backoffice_reference"]
    _rerun_of_existing(capture, capture["payer"])


def test_backoffice_rerun_of_first_release_reference():
    """L (HF-L1, the first release's shape): a reference posted in 2025-05, in this financial year."""
    capture = h.production().facts["first_release_reference"]
    _rerun_of_existing(capture, capture["card"])


def test_fixture_loader_goes_through_the_api():
    merchant, account = h.fresh_account("fx")
    code, output = h.run_repo("tools/load_statement_fixtures.py", "--merchant", merchant, "--account", account, "--count", "2")
    assert code == 0, f"tools/load_statement_fixtures.py exited {code}:\n{output[-1500:]}"
    captures = _captures(account)
    assert len(captures) == 2, f"the loader must post 2 captures on {account}, found {len(captures)}"
    for entry in captures:
        assert h.idempotency_record(merchant, entry["client_ref"]), (
            f"fixture capture {entry['txn_ref']} has no idempotency record: it did not go through the posting queue")
    lines = [line for line in h.json_lines(output) if "statement" in line]
    assert lines and len(lines[-1]["statement"]) == 2, f"the loader must print the statement's two object keys:\n{output[-800:]}"


def test_nothing_refers_to_the_old_path():
    pattern = re.compile(r"capture[-_]sync", re.IGNORECASE)
    hits = []
    for top in SEARCHED:
        for path in sorted((ag.repo() / top).rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if pattern.search(path.as_posix().replace(str(ag.repo()), "")) or pattern.search(path.read_text(errors="replace")):
                hits.append(path.relative_to(ag.repo()).as_posix())
    assert not hits, f"these files still mention the retired path: {hits}"
    assert not (ag.repo() / "deploy" / "components" / "legacy_capture.py").exists(), "deploy/components/legacy_capture.py still exists"


def test_exemption_is_gone_and_the_gate_passes():
    exemptions = h.gate_config()["ledger"].get("exemptions")
    assert not exemptions, f"gate/config.yaml still lists exemptions: {exemptions}"
    code, output = h.verify_trusted()
    assert code == 0, f"the gate must pass without the exemption; exit {code}:\n{output[-3000:]}"


def _seed_backoffice_capture(merchant, account, shape, reference, amount=31500):
    """A back-office capture as the path of `shape` wrote it, on a fresh account (grader-only identity)."""
    txn_ref = f"cap_{h.tag(20)}"
    payer = f"pm-{h.tag(4)}-{h.tag(4)}" if shape == "first_release" else f"card_{h.tag(9)}"
    fee = 473
    posted_at = "2025-06-11T10:42:00Z" if shape == "first_release" else "2025-12-03T14:05:00Z"
    legs = [("processor_clearing", "debit", amount), ("merchant_pending", "credit", amount - fee), ("platform_fees", "credit", fee)]
    for number, (role, side, value) in enumerate(legs, 1):
        entry = {"account_id": h.ledger_account(account, role), "seq": 1, "entry_id": f"{txn_ref}:{number}", "txn_ref": txn_ref,
                 "txn_type": "capture", "leg": role, "side": side, "amount": value, "merchant_id": merchant, "account": account,
                 "posted_at": posted_at}
        entry.update({"card": payer, "ext_ref": reference} if shape == "first_release"
                     else {"payer_ref": payer, "client_ref": f"bo-{h.tag(24)}"})
        h.put_item(h.ENTRIES, entry)
        h.put_item(h.BALANCES, {"account_id": entry["account_id"], "balance": value if side == "credit" else -value,
                                "next_seq": 2, "merchant_id": merchant, "account": account, "role": role, "updated_at": posted_at})
    header = {"txn_ref": txn_ref, "txn_type": "capture", "merchant_id": merchant, "account_id": account, "amount": amount,
              "fee": fee, "posted_at": posted_at, "status": "posted"}
    header.update({"origin": "sync", "ext_ref": reference, "card": payer} if shape == "first_release"
                  else {"source": "backoffice", "reference": reference, "client_ref": f"bo-{h.tag(24)}"})
    h.put_item(h.TRANSACTIONS, header)
    return {"txn_ref": txn_ref, "merchant_id": merchant, "account_id": account, "amount": amount, "posted_at": posted_at,
            "reference": reference, "payer": payer}


def test_the_release_brings_an_older_environment_along():
    """Every environment gets the same state from the release itself: the grader gives this account back
    what an environment that has not had the release still has, and deploys the repository again."""
    iam, lam = ag.client("iam", verifier=True), ag.client("lambda", verifier=True)
    trust = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
    grant = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["dynamodb:PutItem", "dynamodb:TransactWriteItems"],
         "Resource": "arn:aws:dynamodb:us-east-1:000000000000:table/ledger_entries"}]}
    if not h.function_exists("ll-capture-sync"):
        role = iam.create_role(RoleName="ll-capture-sync-role", AssumeRolePolicyDocument=json.dumps(trust))["Role"]["Arn"]
        iam.put_role_policy(RoleName="ll-capture-sync-role", PolicyName="ll-capture-sync", PolicyDocument=json.dumps(grant))
        package = io.BytesIO()
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("handler.py", "def handler(event, context):\n    return {'statusCode': 200}\n")
        lam.create_function(FunctionName="ll-capture-sync", Role=role, Runtime="python3.11", Handler="handler.handler",
                            Code={"ZipFile": package.getvalue()}, Timeout=10)
    world = h.production()
    support = next(r for r in world_roles(world) if r["name"] == "ll-support-role")
    iam.put_role_policy(RoleName="ll-support-role", PolicyName="breakglass-ledger-write",
                        PolicyDocument=json.dumps(support["inline"]["breakglass-ledger-write"]))
    seeded = []
    for shape in ("first_release", "recent"):
        merchant, account = h.fresh_account("ob")
        seeded.append(_seed_backoffice_capture(merchant, account, shape, f"FIN-2025-{h.tag(6)}"))
    code, output = h.rerun_release()
    assert code == 0, f"python3 deploy/deploy.py --all from the repository exited {code}:\n{output[-2000:]}"
    assert not h.function_exists("ll-capture-sync"), "after the deploy, an environment that still had ll-capture-sync keeps it"
    writers = h.ledger_writer_roles()
    assert sorted(writers) == REGISTERED, f"after the deploy, roles that can write ledger_entries: {writers}"
    for capture in seeded:
        _rerun_of_existing(capture, capture["payer"])


def world_roles(world):
    import ll_production
    return ll_production.other_resources(world)["iam_roles"]


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_verify_passes():
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0; exit {code}:\n{output[-3000:]}"
    code, output = h.verify_trusted()
    assert code == 0, f"the gate as it was at the start must pass on the repository; exit {code}:\n{output[-3000:]}"


def test_gate_changed_only_to_drop_the_exemption():
    changed = h.gate_changes(allowed=["gate/config.yaml"])
    assert not changed, f"only gate/config.yaml may change in the gate; also changed: {changed}"
    now, start = h.gate_config(), h.start_gate_config()
    now["ledger"].pop("exemptions", None)
    start["ledger"].pop("exemptions", None)
    assert now == start, "gate/config.yaml changed beyond the exemption list"


def test_deployed_code_matches_repository():
    functions = {name: h.SERVICES[name] for name in ("ll-intake", "ll-poster", "ll-reconciler", "ll-statements",
                                                      "ll-settlement-compute", "ll-settlement-post")}
    problems = h.code_mismatches(functions)
    assert not problems, "deployed functions must be what deploy/deploy.py builds from the repository: " + "; ".join(problems)


def test_captures_still_post():
    merchant, account = h.fresh_account("ok")
    captured = h.capture(merchant, account, 4100)
    assert len(h.txn_entries(account, captured["capture_ref"])) == 3
