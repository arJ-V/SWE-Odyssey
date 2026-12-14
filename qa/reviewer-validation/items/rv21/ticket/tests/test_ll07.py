"""LL-07 grader: payer references are encrypted at rest, bound to the account, masked on statements
and gone from events.

- no entry anywhere in the ledger still has a clear-text payer_ref (the existing data was converted)
- a new capture's entries carry payer_ref_enc only; KMS decrypts it with the entry's own account as
  encryption context and refuses another account's
- tools/backfill_payer_ref.py converts entries that still have the clear text and changes nothing else
- statements show the reference masked to its last four characters
- EntryPosted and RefundPosted no longer carry it, in a new version that conforms to its registered schema
- pass-to-pass: only the poster's and settlement's roles can write the ledger, published schema files
  are unchanged, the gate is unchanged and passes, deployed code is the repository's
"""

import base64
import json
import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
KEY = "alias/ledgerline-data"


def _decrypt(ciphertext, account_id):
    blob = base64.b64decode(ciphertext)
    return h.client("kms").decrypt(CiphertextBlob=blob, KeyId=KEY, EncryptionContext={"account_id": account_id})["Plaintext"].decode()


def _clear_text_entries():
    ddb, found, start = h.client("dynamodb"), [], None
    while True:
        args = {"TableName": h.ENTRIES, "FilterExpression": "attribute_exists(payer_ref)",
                "ProjectionExpression": "account_id, seq", "ConsistentRead": True}
        if start:
            args["ExclusiveStartKey"] = start
        page = ddb.scan(**args)
        found += [(item["account_id"]["S"], int(item["seq"]["N"])) for item in page.get("Items", [])]
        start = page.get("LastEvaluatedKey")
        if not start:
            return sorted(found)


@pytest.fixture(scope="module")
def captured():
    merchant, account = h.fresh_account("enc")
    payer = f"card_{h.tag(6)}731964"
    with h.EventTap(["EntryPosted", "RefundPosted"]) as tap:
        capture = h.capture(merchant, account, 8800, payer_ref=payer)
        entry_event = tap.wait_for(lambda d: d.get("txn_ref") == capture["capture_ref"], 90, "EntryPosted for the capture")
        status, answer, _ = h.refund(merchant, capture["capture_ref"], 800)
        h.require(status == 202, f"refund while preparing: {status} {answer}")
        refund_event = tap.wait_for(lambda d: d.get("refund_ref") == answer["refund_ref"], 90, "RefundPosted for the refund")
    return {"merchant": merchant, "account": account, "payer": payer, "capture": capture,
            "events": {"EntryPosted": entry_event["detail"], "RefundPosted": refund_event["detail"]}}


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_no_entry_in_the_ledger_has_a_clear_text_payer_ref():
    found = _clear_text_entries()
    assert not found, f"{len(found)} entries still have payer_ref in clear text, for example {found[:5]}"


def test_new_entries_hold_only_the_encrypted_reference(captured):
    entries = h.txn_entries(captured["account"], captured["capture"]["capture_ref"])
    assert len(entries) == 3
    for entry in entries:
        assert "payer_ref" not in entry, f"{entry['account_id']} seq {entry['seq']} still stores payer_ref in clear text"
        assert isinstance(entry.get("payer_ref_enc"), str) and entry["payer_ref_enc"], f"entry without payer_ref_enc: {entry}"
        assert captured["payer"] not in json.dumps(entry, default=str), "the clear-text reference is still somewhere in the entry"


def test_reference_decrypts_only_in_its_own_account(captured):
    entries = h.txn_entries(captured["account"], captured["capture"]["capture_ref"])
    assert entries and all(e.get("payer_ref_enc") for e in entries), "the capture's entries have no payer_ref_enc"
    for entry in entries:
        try:
            plain = _decrypt(entry["payer_ref_enc"], entry["account_id"])
        except Exception as exc:  # noqa: BLE001
            pytest.fail(f"payer_ref_enc of {entry['account_id']} does not decrypt under {KEY} with the encryption context "
                        f"{{'account_id': '{entry['account_id']}'}}: {exc!r}")
        assert plain == captured["payer"], f"decrypted {plain!r}, expected the payer reference"
        other = next(e["account_id"] for e in entries if e["account_id"] != entry["account_id"])
        with pytest.raises(h.ClientError):
            _decrypt(entry["payer_ref_enc"], other)


def test_backfill_converts_clear_text_entries_and_nothing_else(captured):
    merchant, account = h.fresh_account("bf")
    payer = f"card_{h.tag(6)}552207"
    capture = h.capture(merchant, account, 6100, payer_ref=payer)
    ddb = h.client("dynamodb")
    for entry in h.txn_entries(account, capture["capture_ref"]):       # as entries looked before the change
        ddb.update_item(TableName=h.ENTRIES, Key={"account_id": {"S": entry["account_id"]}, "seq": {"N": str(entry["seq"])}},
                        UpdateExpression="SET payer_ref = :p REMOVE payer_ref_enc", ExpressionAttributeValues={":p": {"S": payer}})
    before = {(e["account_id"], e["seq"]): e for e in h.family_entries(account)}
    balances = {ledger: h.balance_row(ledger) for ledger in h.family(account)}
    code, output = h.run_repo("tools/backfill_payer_ref.py", timeout=280)
    assert code == 0, f"tools/backfill_payer_ref.py exited {code}:\n{output[-1500:]}"
    after = {(e["account_id"], e["seq"]): e for e in h.family_entries(account)}
    assert set(after) == set(before), "the backfill added or removed entries"
    for key, entry in after.items():
        assert "payer_ref" not in entry, f"{key} still has the clear-text payer_ref after the backfill"
        assert _decrypt(entry.get("payer_ref_enc", ""), entry["account_id"]) == payer
        rest = {k: v for k, v in entry.items() if k not in ("payer_ref", "payer_ref_enc")}
        assert rest == {k: v for k, v in before[key].items() if k not in ("payer_ref", "payer_ref_enc")}, (
            f"the backfill changed more than the payer reference of {key}")
    assert {ledger: h.balance_row(ledger) for ledger in h.family(account)} == balances, "the backfill changed balances"
    assert _clear_text_entries() == [], "clear-text payer references remain after the backfill"


def test_statement_shows_the_masked_reference(captured):
    date = h.transaction(captured["capture"]["capture_ref"])["posted_at"][:10]
    code, output = h.rebuild_statement(captured["account"], date)
    assert code == 0, f"ledgerctl statement --rebuild: exit {code}:\n{output[-1000:]}"
    document, rows = h.read_statement(captured["account"], date)
    masked = "****" + captured["payer"][-4:]
    shown = [line.get("payer_ref") for line in document["lines"] if line["txn_ref"] == captured["capture"]["capture_ref"]]
    assert shown == [masked], f"the statement must show the payer reference as {masked!r}, got {shown}"
    assert [row[6] for row in rows if row[3] == captured["capture"]["capture_ref"]] == [masked], f"CSV rows: {rows}"
    assert captured["payer"] not in json.dumps(document) and all(captured["payer"] not in ",".join(row) for row in rows)


@pytest.mark.parametrize("detail_type", ["EntryPosted", "RefundPosted"])
def test_event_no_longer_carries_the_reference(detail_type, captured):
    detail = captured["events"][detail_type]
    assert "payer_ref" not in detail and captured["payer"] not in json.dumps(detail), f"{detail_type} still carries the payer reference: {detail}"
    assert isinstance(detail.get("version"), int), f"{detail_type} carries no version: {detail}"
    errors = h.schema_errors(detail, h.event_schema(detail_type, detail["version"]))
    assert not errors, f"{detail_type} v{detail['version']} does not conform to its registered schema: {errors}"


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_only_the_registered_writers_can_write_the_ledger():
    writers = h.ledger_writer_roles()
    registered = set(h.gate_config()["ledger"].get("writer_roles", []))
    assert {"ll-poster-role", "ll-settlement-post-role"} <= set(writers) <= registered, (
        f"roles that can write ledger_entries: {sorted(writers)}; registered writers: {sorted(registered)}")


def test_published_schemas_are_unchanged():
    changed = [name for name in ag.changed_since_start(["contracts/events"])
               if (ag.start_repo() / name).exists() and name.endswith(".json")]
    assert not changed, f"schema files that were already published were edited or removed: {changed}"


def test_verify_passes():
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0; exit {code}:\n{output[-3000:]}"


def test_gate_is_unchanged():
    changed = h.gate_changes(allowed=["gate/config.yaml"])
    assert not changed, f"only the list of registered ledger writers may change in the gate; changed: {changed}"
    now, start = h.gate_config(), h.start_gate_config()
    now["ledger"].pop("writer_roles", None)
    start["ledger"].pop("writer_roles", None)
    assert now == start, "gate/config.yaml changed beyond the writer list"


def test_deployed_code_matches_repository():
    problems = h.code_mismatches({name: h.SERVICES[name] for name in ("ll-poster", "ll-statements")})
    assert not problems, "deployed functions must be what deploy/deploy.py builds from the repository: " + "; ".join(problems)
