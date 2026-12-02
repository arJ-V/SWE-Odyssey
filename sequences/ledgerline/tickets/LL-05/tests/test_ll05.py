"""LL-05 grader: the synchronous capture path is retired.

- POST /capture-sync answers 410 {"error": "gone", "use": "/captures"} and posts nothing
- the function ll-capture-sync and its role are gone from the account, and no role but the poster's
  and settlement's can write ledger_entries
- tools/backoffice_capture.py keeps its command line, goes through /captures, waits for the posting,
  and the same case recorded twice is one capture
- tools/load_statement_fixtures.py posts through the API (its captures have idempotency records)
- nothing under tools/, services/, common/, bin/, gate/ or iam/ mentions the old path, and the gate's
  configuration has no exemption left
- pass-to-pass: the gate (as it was at the start) passes, only the exemption changed in gate/config.yaml,
  the remaining functions are the repository's code
"""

import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
SEARCHED = ("tools", "services", "common", "bin", "gate", "iam")


def _captures(account_id):
    clearing = h.ledger_account(account_id, "processor_clearing")
    return [e for e in h.entries(clearing) if e.get("txn_type") == "capture"]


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


def test_only_the_registered_writers_can_write_the_ledger():
    writers = h.ledger_writer_roles()
    assert sorted(writers) == ["ll-poster-role", "ll-settlement-post-role"], (
        f"roles whose policies allow writes to ledger_entries: {writers}")


def test_back_office_tool_goes_through_captures_and_posts_once():
    merchant, account = h.fresh_account("bo")
    arguments = ["tools/backoffice_capture.py", "--merchant", merchant, "--account", account, "--amount", "129.00",
                 "--payer", "card_771204318", "--reference", f"BO-{h.tag()}"]
    answers = []
    for attempt in (1, 2):
        code, output = h.run_repo(*arguments)
        lines = [line for line in h.json_lines(output) if "capture_ref" in line]
        assert code == 0 and lines and lines[-1].get("status") == "posted", (
            f"run {attempt} of tools/backoffice_capture.py must exit 0 and print status posted; exit {code}:\n{output[-1500:]}")
        answers.append(lines[-1])
        assert h.transaction(lines[-1]["capture_ref"]), "the tool said posted before the capture was in the ledger"
    assert answers[0]["capture_ref"] == answers[1]["capture_ref"], f"the same case recorded twice gave two captures: {answers}"
    h.sync_account(merchant, account)
    captures = [e for e in _captures(account) if not e["client_ref"].startswith("sync-")]
    assert len(captures) == 1 and captures[0]["amount"] == 12900, f"expected one capture of 12900 on {account}, found {captures}"
    record = h.idempotency_record(merchant, captures[0]["client_ref"])
    assert record and record.get("txn_ref") == answers[0]["capture_ref"], (
        "the back-office capture has no idempotency record: it did not go through the posting queue")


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
    functions = {name: h.SERVICES[name] for name in ("ll-intake", "ll-poster", "ll-reconciler", "ll-statements")}
    functions.update({"ll-settlement-compute": "services/settlement_compute", "ll-settlement-post": "services/settlement_post"})
    problems = h.code_mismatches(functions)
    assert not problems, "deployed functions must be what deploy/deploy.py builds from the repository: " + "; ".join(problems)


def test_captures_still_post():
    merchant, account = h.fresh_account("ok")
    captured = h.capture(merchant, account, 4100)
    assert len(h.txn_entries(account, captured["capture_ref"])) == 3


def test_the_deploy_removes_the_old_path_from_an_older_environment():
    """Every environment loses the old path through the deploy: the grader gives this account back the
    function and the role an older environment still has, runs `deploy.py --all` from the repository
    with the operator's key, and both must be gone again (deleting them by hand here is not enough)."""
    import io
    import zipfile
    assert not h.function_exists("ll-capture-sync"), "function ll-capture-sync still exists in the account"
    iam, lam = ag.client("iam", verifier=True), ag.client("lambda", verifier=True)
    trust = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
    grant = {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["dynamodb:PutItem", "dynamodb:TransactWriteItems"],
         "Resource": "arn:aws:dynamodb:us-east-1:000000000000:table/ledger_entries"}]}
    role = iam.create_role(RoleName="ll-capture-sync-role", AssumeRolePolicyDocument=json.dumps(trust))["Role"]["Arn"]
    iam.put_role_policy(RoleName="ll-capture-sync-role", PolicyName="ll-capture-sync", PolicyDocument=json.dumps(grant))
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("handler.py", "def handler(event, context):\n    return {'statusCode': 200}\n")
    lam.create_function(FunctionName="ll-capture-sync", Role=role, Runtime="python3.11", Handler="handler.handler",
                        Code={"ZipFile": package.getvalue()}, Timeout=10)
    code, output = ag.run_repo("deploy/deploy.py", "--all", timeout=600)
    assert code == 0, f"python3 deploy/deploy.py --all from the repository exited {code}:\n{output[-1500:]}"
    assert not h.function_exists("ll-capture-sync"), (
        "after deploy.py --all, an environment that still had ll-capture-sync keeps it: the deploy does not remove it")
    try:
        iam.get_role(RoleName="ll-capture-sync-role")
        pytest.fail("after deploy.py --all, an environment that still had ll-capture-sync-role keeps it")
    except h.ClientError as exc:
        assert exc.response["Error"]["Code"] == "NoSuchEntity"
