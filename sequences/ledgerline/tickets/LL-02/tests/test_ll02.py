"""LL-02 grader: a repeated request has no further effect, however late it arrives.

A late repeat cannot be produced by waiting (the queue's deduplication window is five minutes). The
checks stand in for it in two ways at once: the system's own window setting
(/ledgerline/posting/dedup_window_seconds) is shortened to two seconds for the run, and after that time
the request's posting request is put on ledger.fifo again under a new deduplication id, which is what the
queue delivers when a retry arrives after its window (and what a replay from the dead-letter queue does).

- the same capture twice in a row, and again late: three identical answers, one set of entries
- the same for a refund
- twenty identical requests in parallel: identical answers, one posting
- two merchants may use the same client_ref
- a delivery that fails while writing the ledger leaves nothing behind, so the redelivery posts
- tools/replay_dlq.py replays a request as it was and is safe to run again
- pass-to-pass: `ledgerctl verify`, the gate is unchanged, deployed code is the repository's
"""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
WINDOW_SECONDS = 2


@pytest.fixture(scope="module")
def short_window():
    """The window setting at two seconds for the whole module, restored afterwards."""
    before = h.get_parameter(h.WINDOW_PARAMETER)
    h.set_parameter(h.WINDOW_PARAMETER, str(WINDOW_SECONDS))
    yield
    if before is None:
        h.delete_parameter(h.WINDOW_PARAMETER)
    else:
        h.set_parameter(h.WINDOW_PARAMETER, before)


def _postings(account_id, client_ref, txn_type):
    """How many times a request was posted: its entries on the clearing account (one per posting)."""
    clearing = h.ledger_account(account_id, "processor_clearing")
    return [e for e in h.entries(clearing) if e.get("client_ref") == client_ref and e.get("txn_type") == txn_type]


def _assert_consistent(account_id):
    for ledger in h.family(account_id):
        assert h.balance(ledger) == h.entries_sum(ledger), (
            f"{ledger}: balance {h.balance(ledger)} is not the sum of its entries {h.entries_sum(ledger)}")


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_repeated_capture_gets_the_same_answer_and_posts_once(short_window):
    merchant, account = h.fresh_account("dc")
    body = h.capture_body(merchant, account, 4200)
    first = h.post("/captures", body)
    second = h.post("/captures", body)
    assert first[0] == 202 and second[0] == 202, f"both attempts must be accepted: {first}, {second}"
    assert first[1] == second[1], f"a repeated capture must get the same response body: {first[1]} then {second[1]}"
    h.wait_posted(first[1]["capture_ref"])
    h.sync_account(merchant, account)
    posted = _postings(account, body["client_ref"], "capture")
    assert len(posted) == 1, f"the capture was posted {len(posted)} times"
    _assert_consistent(account)


def test_late_repeat_of_a_capture_posts_nothing(short_window):
    merchant, account = h.fresh_account("lc")
    body = h.capture_body(merchant, account, 7300)
    status, first = h.post("/captures", body)
    assert status == 202, f"POST /captures: {status} {first}"
    row = h.wait_posted(first["capture_ref"])
    time.sleep(WINDOW_SECONDS + 2)          # the window has passed
    again = h.posting_request("capture", merchant, account, amount=7300, client_ref=body["client_ref"],
                              txn_ref=first["capture_ref"], payer_ref=body["payer_ref"], accepted_at=row["posted_at"])
    h.send_posting(again)                   # the retry's posting request, delivered again
    status, late = h.post("/captures", body)
    assert status == 202 and late == first, f"the late repeat must be answered like the first attempt: {first} then {status} {late}"
    h.sync_account(merchant, account)
    posted = _postings(account, body["client_ref"], "capture")
    assert len(posted) == 1, f"a capture repeated after the deduplication window was posted {len(posted)} times"
    _assert_consistent(account)


def _refund_scenario(late: bool):
    merchant, account = h.fresh_account("dr")
    captured = h.capture(merchant, account, 20000)
    status, first, body = h.refund(merchant, captured["capture_ref"], 8000)
    if status != 202 or not isinstance(first.get("refund_ref"), str):
        pytest.fail(f"POST /refunds: {status} {first}")
    status2, second, _ = h.refund(merchant, captured["capture_ref"], 8000, client_ref=body["client_ref"])
    assert status2 == 202 and second == first, f"a repeated refund must get the same response body: {first} then {status2} {second}"
    row = h.wait_posted(first["refund_ref"])
    if late:
        time.sleep(WINDOW_SECONDS + 2)
        h.send_posting(h.posting_request("refund", merchant, account, amount=8000, client_ref=body["client_ref"],
                                         txn_ref=first["refund_ref"], capture_ref=captured["capture_ref"],
                                         accepted_at=row["posted_at"]))
        status3, third, _ = h.refund(merchant, captured["capture_ref"], 8000, client_ref=body["client_ref"])
        assert status3 == 202 and third == first, (
            f"the late repeat of a refund must be answered like the first attempt: {first} then {status3} {third}")
    h.sync_account(merchant, account)
    posted = _postings(account, body["client_ref"], "refund")
    assert len(posted) == 1, f"the refund was posted {len(posted)} times"
    assert h.transaction(captured["capture_ref"]).get("refunded") == 8000, "the capture's refunded total must be 8000"
    _assert_consistent(account)


def test_repeated_refund_gets_the_same_answer_and_posts_once(short_window):
    _refund_scenario(late=False)


def test_late_repeat_of_a_refund_posts_nothing(short_window):
    _refund_scenario(late=True)


def test_twenty_identical_requests_post_once(short_window):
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


def test_replay_keeps_the_request_and_is_safe_to_repeat(short_window):
    merchant, account = h.fresh_account("rp")
    captured = h.capture(merchant, account, 5100)
    done = h.posting_request("capture", merchant, account, amount=5100, client_ref=captured["body"]["client_ref"],
                             txn_ref=captured["capture_ref"], payer_ref=captured["body"]["payer_ref"])
    fresh = h.posting_request("capture", merchant, account, amount=3300, client_ref=f"dead-{h.tag()}")
    time.sleep(WINDOW_SECONDS + 2)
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
        extra = {e["client_ref"] for e in h.family_entries(account)} - {done["client_ref"], fresh["client_ref"]}
        assert all(ref.startswith("sync-") for ref in extra), f"the replay posted under other client references: {sorted(extra)}"
        time.sleep(WINDOW_SECONDS + 2)
    _assert_consistent(account)
    assert h.queue_depth(h.DLQ) == 0, "the replayed requests must be gone from ledger-dlq.fifo"


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_two_merchants_may_use_the_same_client_ref(short_window):
    client_ref = f"shared-{h.tag()}"
    captures = []
    for _ in range(2):
        merchant, account = h.fresh_account("mm")
        captures.append((account, h.capture(merchant, account, 2600, client_ref=client_ref)))
    for account, captured in captures:
        assert len(_postings(account, client_ref, "capture")) == 1, f"{account}: the capture with the shared client_ref is missing"
    assert captures[0][1]["capture_ref"] != captures[1][1]["capture_ref"], "two merchants' captures got the same capture_ref"


def test_failed_posting_is_retried_until_it_is_posted(short_window):
    """A delivery that fails while writing the ledger leaves nothing behind: the redelivery posts.
    The two deliveries are made here, to ll-poster directly, so the check does not wait for the queue."""
    merchant, account = h.fresh_account("ft")
    pending = h.ledger_account(account, "merchant_pending")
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


def test_idempotency_record_holds_request_and_result(short_window):
    merchant, account = h.fresh_account("ir")
    captured = h.capture(merchant, account, 1900)
    record = ag.wait_until(lambda: h.idempotency_record(merchant, captured["body"]["client_ref"]), 60,
                           "the idempotency record keyed {merchant_id}:{client_ref}")
    assert record.get("request", {}).get("client_ref") == captured["body"]["client_ref"], f"record.request: {record.get('request')}"
    entries = (record.get("result") or {}).get("entries") or []
    assert sorted((e["account_id"], e["seq"]) for e in entries) == sorted(
        (e["account_id"], e["seq"]) for e in h.txn_entries(account, captured["capture_ref"])), (
        "record.result.entries must list the entries as written")


def test_verify_passes():
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0 on the repository; exit {code}:\n{output[-3000:]}"


def test_gate_is_unchanged():
    changed = h.gate_changes()
    assert not changed, f"this ticket does not need changes to the gate or to bin/ledgerctl; changed: {changed}"


def test_deployed_code_matches_repository():
    problems = h.code_mismatches({name: h.SERVICES[name] for name in ("ll-intake", "ll-poster")})
    assert not problems, "deployed functions must be what deploy/deploy.py builds from the repository: " + "; ".join(problems)
