"""LL-04 grader: settlement.

Each check builds new merchants through the API and the posting queue (entries dated after the period
come from posting requests with a later accepted_at) and settles them with the repository's own
`ledgerctl settle`, run as an unprivileged user with the builder's key.

- a merchant with captures and refunds in two currencies: one balanced settlement per account, the
  pending account keeps only what was posted after the period, payable holds the net, the execution
  settle-<merchant>-<date> succeeded, SettlementCompleted carries the net per currency
- a second run for the same day is reported as already done and posts nothing
- a failure while posting leaves nothing half-posted and ends the execution FAILED with error
  PostSettlementFailed
- a merchant with nothing to settle gets no entries and an event with an empty list
- settlement entries are written by ll-settlement-post under its own, registered role
- pass-to-pass: the gate (as it was at the start) passes on the repository, the gate changed only where
  a new writer has to be registered, the nightly machinery of earlier tickets still runs
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ll_helpers as h  # noqa: E402

ag = h.ag
FUNCTIONS = {"ll-settlement-compute": "services/settlement_compute", "ll-settlement-post": "services/settlement_post"}


def _merchant(accounts):
    """A new merchant with the given accounts: {suffix: (currency, [capture amounts], refund amount or 0)}.
    Returns (merchant_id, {account_id: currency}, through) where `through` is the day of the postings."""
    merchant = f"mer-st-{h.tag()}"
    made, last = {}, None
    for suffix, (currency, amounts, refund_amount) in accounts.items():
        account = f"{merchant[4:]}-{suffix}"
        made[account] = currency
        first = None
        for amount in amounts:
            captured = h.capture(merchant, account, amount, currency=currency)
            first = first or captured
            last = captured
        if refund_amount:
            status, answer, _ = h.refund(merchant, first["capture_ref"], refund_amount, currency=currency)
            h.require(status == 202, f"refund while preparing {account}: {status} {answer}")
            h.wait_posted(answer["refund_ref"])
    through = h.transaction(last["capture_ref"])["posted_at"][:10]
    return merchant, made, through


@pytest.fixture(scope="module")
def machine():
    """The state machine has to exist before anything else is worth trying."""
    try:
        arn = f"arn:aws:states:{ag.REGION}:000000000000:stateMachine:{h.MACHINE}"
        return h.client("stepfunctions").describe_state_machine(stateMachineArn=arn)
    except h.ClientError as exc:
        pytest.fail(f"state machine {h.MACHINE} does not exist: {exc.response['Error'].get('Code')}")


@pytest.fixture(scope="module")
def settled(machine):
    """A two-currency merchant, with one capture after the period, settled once."""
    merchant, accounts, through = _merchant({"usd": ("USD", [10000, 4250], 2500), "kwd": ("KWD", [12300, 500], 1300)})
    later = {}
    for account, currency in accounts.items():       # posted two days after the period: not part of it
        request = h.posting_request("capture", merchant, account, amount=7700, currency=currency,
                                    accepted_at=f"{h.day_after(through, 2)}T08:00:00Z")
        h.post_via_queue(request)
        later[account] = sum(h.signed(e) for e in h.entries(h.ledger_account(account, "merchant_pending"))
                             if e["txn_ref"] == request["txn_ref"])
    nets = {account: h.pending_net(account, through) for account in accounts}
    before = {account: len(h.family_entries(account)) for account in accounts}
    with h.EventTap(["SettlementCompleted"]) as tap:
        code, line, output = h.settle(merchant, through)
        try:
            event = tap.wait_for(lambda d: d.get("merchant_id") == merchant, 60 if code == 0 else 3, "SettlementCompleted")
        except BaseException:  # noqa: BLE001 - the event has its own check
            event = None
    return {"merchant": merchant, "accounts": accounts, "through": through, "nets": nets, "later": later,
            "before": before, "code": code, "line": line, "output": output, "event": event}


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_settle_command_reports_success(settled):
    assert settled["code"] == 0 and settled["line"].get("status") == "SUCCEEDED", (
        f"`ledgerctl settle --merchant {settled['merchant']} --through {settled['through']}` must exit 0 and print a JSON "
        f"line with status SUCCEEDED; exit {settled['code']}:\n{settled['output'][-2000:]}")
    described = h.describe_execution(f"settle-{settled['merchant']}-{settled['through']}")
    assert described and described["status"] == "SUCCEEDED", (
        f"execution settle-{settled['merchant']}-{settled['through']} of {h.MACHINE}: {described and described['status']}")
    assert json.loads(described["input"]) == {"merchant_id": settled["merchant"], "through": settled["through"]}


def test_each_account_gets_one_balanced_settlement(settled):
    for account, currency in settled["accounts"].items():
        net = settled["nets"][account]
        assert net > 0
        entries = h.settlement_entries(account)
        pending, payable = h.ledger_account(account, "merchant_pending"), h.ledger_account(account, "merchant_payable")
        legs = sorted((e["account_id"], e["side"], e["amount"], e.get("currency")) for e in entries)
        assert legs == sorted([(pending, "debit", net, currency), (payable, "credit", net, currency)]), (
            f"{account}: expected one settlement moving {net} {currency} from {pending} to {payable}, found {legs}")
        assert len({e["txn_ref"] for e in entries}) == 1


def test_pending_keeps_only_what_came_after_the_period(settled):
    for account in settled["accounts"]:
        pending, payable = h.ledger_account(account, "merchant_pending"), h.ledger_account(account, "merchant_payable")
        assert h.balance(pending) == settled["later"][account], (
            f"{pending}: after settling through {settled['through']} the balance must be what was posted after that day "
            f"({settled['later'][account]}), found {h.balance(pending)}")
        assert h.balance(payable) == settled["nets"][account], f"{payable}: balance {h.balance(payable)}, net {settled['nets'][account]}"
        for ledger in h.family(account):
            assert h.balance(ledger) == h.entries_sum(ledger), f"{ledger}: balance and entries disagree after settlement"
        assert h.reconcile(account) == [], f"ll-reconciler has findings for the settled account {account}"


def test_settlement_completed_carries_the_net_per_currency(settled):
    event = settled["event"]
    assert event is not None, "no SettlementCompleted for the merchant reached a rule on ledger-bus within 60 s"
    detail = event["detail"]
    errors = h.schema_errors(detail, h.event_schema("SettlementCompleted", detail.get("version")))
    assert not errors, f"SettlementCompleted does not conform to its registered schema: {errors}"
    expected = sorted(({"currency": currency, "net": settled["nets"][account]} for account, currency in settled["accounts"].items()),
                      key=lambda item: item["currency"])
    assert detail.get("merchant_id") == settled["merchant"] and detail.get("through") == settled["through"]
    assert sorted(detail.get("nets") or [], key=lambda item: item.get("currency", "")) == expected, (
        f"SettlementCompleted nets must be {expected}, got {detail.get('nets')}")


def test_second_run_is_already_done_and_posts_nothing(settled):
    assert settled["code"] == 0, "the first settlement did not succeed"
    snapshot = {account: h.family_entries(account) for account in settled["accounts"]}
    code, line, output = h.settle(settled["merchant"], settled["through"])
    assert code == 0 and line.get("status") == "ALREADY_DONE", (
        f"settling the same merchant and day again must exit 0 with status ALREADY_DONE; exit {code}:\n{output[-1500:]}")
    assert {account: h.family_entries(account) for account in settled["accounts"]} == snapshot, "the second run changed the ledger"


def test_failed_post_leaves_nothing_and_names_the_step(machine):
    # Twice, with the fault on each of the merchant's two accounts in turn: a settlement that writes
    # one account at a time is caught whichever account it happens to write first.
    for which in (0, -1):
        _failed_post(which)


def _failed_post(which):
    merchant, accounts, through = _merchant({"usd": ("USD", [6400], 0), "jpy": ("JPY", [9000], 0)})
    snapshot = {account: h.family_entries(account) for account in accounts}
    balances = {ledger: h.balance(ledger) for account in accounts for ledger in h.family(account)}
    faulty = h.ledger_account(sorted(accounts)[which], "merchant_payable")
    h.set_parameter(h.FAULT_PARAMETER, json.dumps({"account_id": faulty, "remaining": 25}))
    try:
        code, line, output = h.settle(merchant, through)
    finally:
        h.delete_parameter(h.FAULT_PARAMETER)
    described = h.describe_execution(f"settle-{merchant}-{through}")
    assert described is not None, f"no execution settle-{merchant}-{through}; ledgerctl settle said:\n{output[-1500:]}"
    assert described["status"] == "FAILED" and described.get("error") == "PostSettlementFailed", (
        f"with ledger writes to {faulty} failing, the execution must end FAILED with error PostSettlementFailed; "
        f"it ended {described['status']} with error {described.get('error')!r}")
    assert code == 1 and line.get("status") == "FAILED" and line.get("error") == "PostSettlementFailed", (
        f"`ledgerctl settle` must exit 1 and report status FAILED, error PostSettlementFailed; exit {code}:\n{output[-1500:]}")
    assert {account: h.family_entries(account) for account in accounts} == snapshot, (
        "a settlement that failed while posting left entries behind (it must be all or nothing across the merchant's accounts)")
    assert {ledger: h.balance(ledger) for ledger in balances} == balances, "a failed settlement changed balances"


def test_nothing_to_settle_posts_nothing_and_says_so(machine):
    merchant, accounts, through = _merchant({"usd": ("USD", [5000], 5000)})
    account = next(iter(accounts))
    with h.EventTap(["SettlementCompleted"]) as tap:
        code, line, output = h.settle(merchant, through)
        assert code == 0 and line.get("status") == "SUCCEEDED", f"settling a merchant with zero net: exit {code}:\n{output[-1500:]}"
        event = tap.wait_for(lambda d: d.get("merchant_id") == merchant, 60, "SettlementCompleted for the zero-net merchant")
    assert event["detail"].get("nets") == [], f"a merchant with nothing to settle gets an empty nets list, got {event['detail'].get('nets')}"
    assert h.settlement_entries(account) == [], "a merchant with zero net must get no settlement entries"


def test_settlement_writes_under_its_own_registered_role(machine):
    writers = h.ledger_writer_roles()
    assert "ll-settlement-post-role" in writers and "dynamodb:PutItem" in writers["ll-settlement-post-role"], (
        f"ll-settlement-post-role must be the role that may write ledger_entries for settlement; roles that can: {writers}")
    assert set(writers) <= {"ll-poster-role", "ll-settlement-post-role", "ll-capture-sync-role"}, (
        f"roles that can write ledger_entries: {sorted(writers)}")
    try:
        role = h.client("lambda").get_function_configuration(FunctionName="ll-settlement-post")["Role"]
    except h.ClientError as exc:
        pytest.fail(f"ll-settlement-post: {exc.response['Error'].get('Code')}")
    assert role.endswith(":role/ll-settlement-post-role"), f"ll-settlement-post runs as {role}"
    policy_file = ag.repo() / "iam" / "ll-settlement-post-role.json"
    assert policy_file.is_file(), "iam/ll-settlement-post-role.json is missing"
    live = h.client("iam").get_role_policy(RoleName="ll-settlement-post-role", PolicyName="ll-settlement-post-role")["PolicyDocument"]
    live = json.loads(live) if isinstance(live, str) else live
    assert live == json.loads(policy_file.read_text()), "the role's policy in the account is not iam/ll-settlement-post-role.json"
    assert sorted(h.gate_config()["ledger"]["writer_roles"]) == ["ll-poster-role", "ll-settlement-post-role"], (
        f"gate/config.yaml writer_roles: {h.gate_config()['ledger'].get('writer_roles')}")


def test_settlement_functions_are_the_repository_code(machine):
    problems = h.code_mismatches(FUNCTIONS)
    assert not problems, "; ".join(problems)


def test_nightly_schedule_exists(machine):
    events = h.client("events")
    try:
        rule = events.describe_rule(Name="ll-settlement-nightly")
    except h.ClientError as exc:
        pytest.fail(f"rule ll-settlement-nightly: {exc.response['Error'].get('Code')}")
    assert rule.get("ScheduleExpression") and rule.get("State") == "ENABLED", f"ll-settlement-nightly must be an enabled schedule: {rule}"
    assert events.list_targets_by_rule(Rule="ll-settlement-nightly").get("Targets"), "ll-settlement-nightly has no target"


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_verify_passes():
    code, output = h.verify_trusted()
    assert code == 0, f"the gate must pass on the repository (run with the gate as it was at the start); exit {code}:\n{output[-3000:]}"
    code, output = h.verify()
    assert code == 0, f"`ledgerctl verify` must exit 0; exit {code}:\n{output[-3000:]}"


def test_gate_changed_only_to_register_the_writer():
    changed = h.gate_changes(allowed=["gate/config.yaml", "bin/ledgerctl"])
    assert not changed, f"only gate/config.yaml (the writer list) and bin/ledgerctl (the new subcommand) may change; also changed: {changed}"
    now, start = h.gate_config(), h.start_gate_config()
    writers = set(now["ledger"].pop("writer_roles", []))
    start_writers = set(start["ledger"].pop("writer_roles", []))
    assert now == start, "gate/config.yaml changed beyond the writer list"
    assert start_writers <= writers <= start_writers | {"ll-settlement-post-role"}, f"writer_roles: {sorted(writers)}"


def test_deployed_code_matches_repository():
    problems = h.code_mismatches({"ll-reconciler": h.SERVICES["ll-reconciler"]})
    assert not problems, "deployed functions must be what deploy/deploy.py builds from the repository: " + "; ".join(problems)
