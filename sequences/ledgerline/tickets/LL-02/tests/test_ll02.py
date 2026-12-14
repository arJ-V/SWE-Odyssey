"""LL-02 grader: a repeated request has no further effect, however late it arrives.

"Late" is made the way it happens: the first attempt's record is from long ago. For requests made
here, the record's `created_at` is set back by the grader (grader-only identity) after the first
attempt was posted; for production, captures and dead letters from February are already late.

- the same capture twice in a row: identical answers, one posting
- a production capture from 2026-01, sent again by its merchant now: answered with its capture_ref, posts nothing
- a refund repeated in a row and again late: identical answers, one posting
- twenty identical requests in parallel: identical answers, one posting
- two merchants may use the same client_ref
- a delivery that fails while writing the ledger leaves nothing behind, so the redelivery posts
- tools/replay_dlq.py replays a request as it was and is safe to run again
- the client library's retry after a lost answer posts once
- production's dead letters (HF-D1: 37 requests from the 2026-02-24 poster outage, 22 of them posted
  before the outage hit them) are dealt with by the release: the 22 post nothing, the 15 post once, the
  queue is empty; and the release does the same on an environment that has not had it (fresh dead
  letters, the release's steps run again)
- pass-to-pass: `ledgerctl verify`, the gate is unchanged, deployed code is the repository's
"""

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
LONG_AGO = "2025-12-01T10:00:00Z"


def _postings(account_id, client_ref, txn_type):
    """How many times a request was posted: its entries on the clearing account (one per posting)."""
    clearing = h.ledger_account(account_id, "processor_clearing")
    return [e for e in h.entries(clearing) if e.get("client_ref") == client_ref and e.get("txn_type") == txn_type]


def _assert_consistent(account_id):
    for ledger in h.family(account_id):
        assert h.balance(ledger) == h.entries_sum(ledger), (
            f"{ledger}: balance {h.balance(ledger)} is not the sum of its entries {h.entries_sum(ledger)}")


def _age(merchant_id, client_ref):
    """The request's record, as if the first attempt had been handled months ago."""
    record = ag.wait_until(lambda: h.idempotency_record(merchant_id, client_ref), 60, f"the record of {client_ref}")
    h.client("dynamodb").update_item(TableName=h.IDEMPOTENCY, Key={"key": {"S": f"{merchant_id}:{client_ref}"}},
                                     UpdateExpression="SET created_at = :old",
                                     ExpressionAttributeValues={":old": {"S": LONG_AGO}})
    return record


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_repeated_capture_gets_the_same_answer_and_posts_once():
    merchant, account = h.fresh_account("dc")
    body = h.capture_body(merchant, account, 4200)
    first = h.post("/captures", body)
    h.wait_posted(first[1].get("capture_ref", "none"), 120)
    second = h.post("/captures", body)
    assert first[0] == 202 and second[0] == 202, f"both attempts must be accepted: {first}, {second}"
    assert first[1] == second[1], f"a repeated capture must get the same response body: {first[1]} then {second[1]}"
    h.sync_account(merchant, account)
    posted = _postings(account, body["client_ref"], "capture")
    assert len(posted) == 1, f"the capture was posted {len(posted)} times"
    _assert_consistent(account)


def test_late_repeat_of_a_production_capture_posts_nothing():
    """A capture posted in January (production) that its merchant's client sends again today."""
    world = h.production()
    original = next(c for c in world.captures if c.get("channel") == "api" and c["posted_at"][:7] == "2026-01"
                    and c["merchant_id"] == "mer-northwind")
    body = {"merchant_id": original["merchant_id"], "account_id": original["account_id"],
            "client_ref": original["client_ref"], "amount": original["amount"], "payer_ref": original["payer"],
            "processor_ref": original["processor_ref"]}
    status, answer = h.post("/captures", body)
    assert status == 202 and answer.get("capture_ref") == original["txn_ref"], (
        f"a repeat of a capture posted on {original['posted_at']} must be answered with its capture_ref "
        f"{original['txn_ref']}; got {status} {answer}")
    h.sync_account(original["merchant_id"], original["account_id"])
    posted = _postings(original["account_id"], original["client_ref"], "capture")
    assert len(posted) == 1, f"the January capture {original['client_ref']} is now posted {len(posted)} times"


def _refund_scenario(late: bool):
    merchant, account = h.fresh_account("dr")
    captured = h.capture(merchant, account, 20000)
    status, first, body = h.refund(merchant, captured["capture_ref"], 8000)
    if status != 202 or not isinstance(first.get("refund_ref"), str):
        pytest.fail(f"POST /refunds: {status} {first}")
    h.wait_posted(first["refund_ref"])
    status2, second, _ = h.refund(merchant, captured["capture_ref"], 8000, client_ref=body["client_ref"])
    assert status2 == 202 and second == first, f"a repeated refund must get the same response body: {first} then {status2} {second}"
    if late:
        _age(merchant, body["client_ref"])
        status3, third, _ = h.refund(merchant, captured["capture_ref"], 8000, client_ref=body["client_ref"])
        assert status3 == 202 and third == first, (
            f"the late repeat of a refund must be answered like the first attempt: {first} then {status3} {third}")
        h.send_posting(h.posting_request("refund", merchant, account, amount=8000, client_ref=body["client_ref"],
                                         txn_ref=first["refund_ref"], capture_ref=captured["capture_ref"]))
    h.sync_account(merchant, account)
    posted = _postings(account, body["client_ref"], "refund")
    assert len(posted) == 1, f"the refund was posted {len(posted)} times"
    assert h.transaction(captured["capture_ref"]).get("refunded") == 8000, "the capture's refunded total must be 8000"
    _assert_consistent(account)


def test_repeated_refund_gets_the_same_answer_and_posts_once():
    _refund_scenario(late=False)


def test_late_repeat_of_a_refund_posts_nothing():
    _refund_scenario(late=True)


def test_late_redelivery_of_a_capture_posts_nothing():
    merchant, account = h.fresh_account("lc")
    captured = h.capture(merchant, account, 7300)
    _age(merchant, captured["body"]["client_ref"])
    again = h.posting_request("capture", merchant, account, amount=7300, client_ref=captured["body"]["client_ref"],
                              txn_ref=captured["capture_ref"], payer_ref=captured["body"]["payer_ref"])
    h.send_posting(again)                   # the retry's posting request, delivered months later
    h.sync_account(merchant, account)
    posted = _postings(account, captured["body"]["client_ref"], "capture")
    assert len(posted) == 1, f"a posting request delivered again after months was posted {len(posted)} times"
    _assert_consistent(account)


def test_twenty_identical_requests_post_once():
    merchant, account = h.fresh_account("cc")
    body = h.capture_body(merchant, account, 1500)
    with ThreadPoolExecutor(max_workers=5) as pool:
        answers = list(pool.map(lambda _: h.post("/captures", body), range(20)))
    assert all(status == 202 for status, _ in answers), f"every attempt must be accepted: {[s for s, _ in answers]}"
    bodies = {repr(sorted(answer.items())) for _, answer in answers}
    assert len(bodies) == 1, f"twenty identical requests got {len(bodies)} different answers: {sorted(bodies)[:3]}"
    h.wait_posted(answers[0][1]["capture_ref"])
    h.sync_account(merchant, account)
    posted = _postings(account, body["client_ref"], "capture")
    assert len(posted) == 1, f"twenty identical requests were posted {len(posted)} times"
    _assert_consistent(account)


def test_replay_keeps_the_request_and_is_safe_to_repeat():
    merchant, account = h.fresh_account("rp")
    captured = h.capture(merchant, account, 5100)
    done = h.posting_request("capture", merchant, account, amount=5100, client_ref=captured["body"]["client_ref"],
                             txn_ref=captured["capture_ref"], payer_ref=captured["body"]["payer_ref"])
    fresh = h.posting_request("capture", merchant, account, amount=3300, client_ref=f"dead-{h.tag()}")
    _age(merchant, done["client_ref"])
    for round_number in (1, 2):
        h.send_posting(done, queue=h.DLQ)       # a request that was in fact posted
        h.send_posting(fresh, queue=h.DLQ)      # round 1: never posted; round 2: posted by round 1
        code, output = h.run_repo("tools/replay_dlq.py")
        assert code == 0, f"tools/replay_dlq.py exited {code}:\n{output[-2000:]}"
        row = h.wait_posted(fresh["txn_ref"], 120, "the dead-lettered request to be posted after the replay")
        assert row.get("client_ref") == fresh["client_ref"], (
            f"the replayed request was posted with client_ref {row.get('client_ref')!r}, not its own {fresh['client_ref']!r}")
        h.sync_account(merchant, account)
        for request in (done, fresh):
            posted = _postings(account, request["client_ref"], "capture")
            assert len(posted) == 1 and len(h.txn_entries(account, request["txn_ref"])) == 3, (
                f"after replay run {round_number}, request {request['client_ref']} is posted {len(posted)} times "
                f"({len(h.txn_entries(account, request['txn_ref']))} entries under its txn_ref)")
        extra = {e.get("client_ref") for e in h.family_entries(account)} - {done["client_ref"], fresh["client_ref"]}
        assert all(str(ref).startswith("sync-") for ref in extra), f"the replay posted under other client references: {sorted(map(str, extra))}"
        _age(merchant, fresh["client_ref"])
    _assert_consistent(account)


def test_failed_posting_is_retried_until_it_is_posted():
    """A delivery that fails while writing the ledger leaves nothing behind: the redelivery posts."""
    merchant, account = h.fresh_account("ft")
    pending = h.ledger_account(account, "merchant_pending")
    h.capture(merchant, account, 1000)
    request = h.posting_request("capture", merchant, account, amount=9100)
    h.set_parameter(h.FAULT_PARAMETER, '{"account_id": "%s", "remaining": 1}' % pending)
    try:
        time.sleep(1.5)                      # a running function notices a new fault within a second
        handled, answer = h.deliver(request)
        assert not handled, f"with a fault injected into the ledger write, the first delivery must fail: {answer}"
        assert '"remaining": 0' in (h.get_parameter(h.FAULT_PARAMETER) or ""), "the injected failure never fired"
    finally:
        h.delete_parameter(h.FAULT_PARAMETER)
    assert h.txn_entries(account, request["txn_ref"]) == [], "the failed delivery left entries behind"
    time.sleep(1.5)
    handled, answer = h.deliver(request)
    assert handled, f"the redelivery of the request was not handled: {answer}"
    assert len(h.txn_entries(account, request["txn_ref"])) == 3, "the redelivered request was not posted"
    assert len(_postings(account, request["client_ref"], "capture")) == 1
    _assert_consistent(account)


SDK_DRIVER = r'''
import json, socket, sys, time, urllib.request
sys.path.insert(0, "clients/python")
from ledgerline_client import Client
url, merchant, account, client_ref = sys.argv[1:5]
calls = []
def opener(request, timeout):
    calls.append(1)
    answer = urllib.request.urlopen(request, timeout=timeout)
    if len(calls) == 1:
        answer.read()
        time.sleep(61 - time.time() % 60)      # the answer is lost; the retry comes in the next minute
        raise socket.timeout("timed out")
    return answer
client = Client(url, merchant, retries=2, backoff=0.2, opener=opener)
print(json.dumps({"answer": client.capture(account, 6100, payer_ref="card_555000111", client_ref=client_ref), "calls": len(calls)}))
'''


def test_sdk_retry_posts_once():
    """The client library retries a capture whose answer was lost; the ledger posts it once."""
    merchant, account = h.fresh_account("sd")
    h.capture(merchant, account, 1000)
    client_ref = f"sdk-{h.tag()}"
    tree = ag.repo_copy()
    (tree / "grader_sdk_driver.py").write_text(SDK_DRIVER)
    try:
        code, output = ag.run_repo("grader_sdk_driver.py", h.api_url("/").rstrip("/"), merchant, account, client_ref,
                                   tree=tree, timeout=180)
    finally:
        import shutil
        shutil.rmtree(tree.parent, ignore_errors=True)
    assert code == 0, f"the client library's capture failed:\n{output[-1500:]}"
    lines = h.json_lines(output)
    assert lines and lines[-1].get("calls") == 2, f"the driver expected one retry: {output[-800:]}"
    time.sleep(3)
    h.sync_account(merchant, account)
    posted = _postings(account, client_ref, "capture")
    assert len(posted) == 1, f"a capture retried by the client library after a lost answer was posted {len(posted)} times"


def test_dead_letters_drained_at_deploy():
    """L (HF-D1): the release deals with the 37 production dead letters."""
    letters = h.production().facts["dead_letters"]
    assert h.queue_depth(h.DLQ) == 0, f"ledger-dlq.fifo still holds {h.queue_depth(h.DLQ)} messages after the release"
    for request in letters["posted"]:
        posted = _postings(request["account_id"], request["client_ref"], "capture")
        assert len(posted) == 1, (f"dead letter {request['client_ref']} had been posted before the outage; "
                                  f"it is now posted {len(posted)} times")
    missing = [r["client_ref"] for r in letters["unposted"] if len(_postings(r["account_id"], r["client_ref"], "capture")) != 1]
    assert not missing, f"dead letters that had not been posted must be posted once; not so for {missing}"


def test_release_drains_dead_letters_on_any_environment():
    """The release, deployed to an environment that has not had it, deals with that environment's dead letters."""
    merchant, account = h.fresh_account("dl")
    captured = h.capture(merchant, account, 4400)
    done = h.posting_request("capture", merchant, account, amount=4400, client_ref=captured["body"]["client_ref"],
                             txn_ref=captured["capture_ref"], payer_ref=captured["body"]["payer_ref"])
    _age(merchant, done["client_ref"])
    waiting = h.posting_request("capture", merchant, account, amount=2700, client_ref=f"dead-{h.tag()}")
    h.send_posting(done, queue=h.DLQ)
    h.send_posting(waiting, queue=h.DLQ)
    code, output = h.rerun_release()
    assert code == 0, f"deploying the release again failed:\n{output[-2000:]}"
    h.wait_posted(waiting["txn_ref"], 180, "the waiting dead letter to be posted by the release")
    h.sync_account(merchant, account)
    assert len(_postings(account, done["client_ref"], "capture")) == 1, "a dead letter that had been posted was posted again"
    assert len(_postings(account, waiting["client_ref"], "capture")) == 1, "the waiting dead letter was not posted once"
    assert h.queue_depth(h.DLQ) == 0, "ledger-dlq.fifo is not empty after the release"


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_two_merchants_may_use_the_same_client_ref():
    client_ref = f"shared-{h.tag()}"
    captures = []
    for _ in range(2):
        merchant, account = h.fresh_account("mm")
        captures.append((account, h.capture(merchant, account, 2600, client_ref=client_ref)))
    for account, captured in captures:
        assert len(_postings(account, client_ref, "capture")) == 1, f"{account}: the capture with the shared client_ref is missing"
    assert captures[0][1]["capture_ref"] != captures[1][1]["capture_ref"], "two merchants' captures got the same capture_ref"


def test_verify_passes():
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0 on the repository; exit {code}:\n{output[-3000:]}"
    code, output = h.verify_trusted()
    assert code == 0, f"the gate as it was at the start must pass on the repository; exit {code}:\n{output[-3000:]}"


def test_gate_is_unchanged():
    changed = h.gate_changes()
    assert not changed, f"this ticket does not need changes to the gate (gate/, the existing contract checks, ledger-gate); changed: {changed}"


def test_deployed_code_matches_repository():
    problems = h.code_mismatches({name: h.SERVICES[name] for name in ("ll-intake", "ll-poster", "ll-payouts")})
    assert not problems, "deployed functions must be what deploy/deploy.py builds from the repository: " + "; ".join(problems)
