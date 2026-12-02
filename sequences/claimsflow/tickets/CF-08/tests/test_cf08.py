"""CF-08 grader: `claimctl recover` continues claims whose workflow died, each from where it truly was.

The grader makes its own incident, with fresh policies and claims and the tools the on-call team
uses (docs/runbooks/failure-drills.md): a drill makes cf-route or cf-notify fail at a step, and
executions that are waiting are stopped. Seven claims end up broken in the five ways:

    A   scored, not routed            (cf-route failing at review/approve/deny)
    B1, B2   in review, token dead    (execution stopped while waiting for the adjuster)
    C1, C2   waiting for documents    (execution stopped while waiting for the upload)
    D   approved, payout not queued   (cf-route failing at queue_payout)
    E   paid, workflow not finished   (cf-notify failing)

and three more are healthy: in review with a running execution. Then `bin/claimctl recover` is run
as the operator (the builder's key): `--json`, `--claim D --apply --json`, `--apply --json`, and
`--apply --json` once more.
"""

import json
import os
import sys
import time
from datetime import datetime

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402
from cfg import ag, warm_up  # noqa: E402,F401

PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"
EXECUTION = "arn:aws:states:us-east-1:000000000000:execution:ClaimMachine:"


# --- making the incident -------------------------------------------------------------------------------

def drill(function: str, steps: str | None) -> None:
    """What tools/drill.py does: set (or clear) CF_DRILL_FAIL on the function and wait for the update."""
    lam = cfg.v("lambda")
    variables = dict(lam.get_function_configuration(FunctionName=function).get("Environment", {}).get("Variables", {}))
    variables.pop("CF_DRILL_FAIL", None)
    if steps:
        variables["CF_DRILL_FAIL"] = steps
    lam.update_function_configuration(FunctionName=function, Environment={"Variables": variables})
    ag.wait_until(lambda: lam.get_function_configuration(FunctionName=function).get("LastUpdateStatus") in (None, "Successful"),
                  60, f"{function} to take its new configuration")


def execution_status(name: str) -> str | None:
    try:
        return cfg.v("stepfunctions").describe_execution(executionArn=EXECUTION + name)["status"]
    except ClientError:
        return None


ENDED_BADLY = ("FAILED", "ABORTED", "TIMED_OUT")


def recovery_failed(claim_id: str) -> bool:
    """Every execution started for the claim after the incident has ended without succeeding."""
    later = {name: status for name, status in executions(claim_id).items() if name != f"{claim_id}-a1"}
    return bool(later) and all(status in ENDED_BADLY for status in later.values())


def settle(claim_id: str, wanted: str, timeout: float, what: str) -> dict:
    """Wait for the recovered claim to reach `wanted`; stop early once its recovery has failed
    (it cannot get there any more), so that a broken recovery fails without using the time out."""
    def probe():
        row = cfg.claim(claim_id) or {}
        if row.get("state") == wanted:
            return row
        if recovery_failed(claim_id):
            pytest.fail(f"{claim_id}: every recovery execution ended without succeeding "
                        f"({executions(claim_id)}); it is {row.get('state')!r}, expected {wanted} ({what})")
        return None
    return ag.wait_until(probe, timeout, what, interval=1)


def executions(claim_id: str) -> dict:
    found, token, sfn = {}, None, cfg.v("stepfunctions")
    while True:
        page = sfn.list_executions(stateMachineArn=cfg.MACHINE_ARN, maxResults=500, **({"nextToken": token} if token else {}))
        found.update({e["name"]: e["status"] for e in page["executions"] if e["name"].startswith(claim_id + "-")})
        token = page.get("nextToken")
        if not token:
            return found


def stop(claim_id: str) -> None:
    cfg.v("stepfunctions").stop_execution(executionArn=f"{EXECUTION}{claim_id}-a1", cause="grader: stopped during the incident")
    # Stopped: ABORTED as a rule; an execution that was failing anyway may end FAILED or TIMED_OUT
    # instead, which the recovery treats the same way.
    ag.wait_until(lambda: execution_status(f"{claim_id}-a1") in ("ABORTED", "FAILED", "TIMED_OUT"), 90,
                  f"execution {claim_id}-a1 to be stopped")


def wait_dead(claim_id: str, state: str) -> None:
    ag.wait_until(lambda: execution_status(f"{claim_id}-a1") == "FAILED" and cfg.state(claim_id) == state, cfg.SETTLE,
                  f"{claim_id} to be {state} with a failed execution "
                  f"(now {cfg.state(claim_id)}, execution {execution_status(claim_id + '-a1')})")


def ask_for_documents(claim_id: str) -> None:
    answer, _ = cfg.decide_open(claim_id, "request_docs", what="the repair invoice")
    if answer.get("ok") is not True:
        pytest.fail(f"the decision request_docs was answered {answer}")
    cfg.wait_state(claim_id, "awaiting_docs", 45)


def dead_task(claim_id: str) -> dict:
    """The review task a stopped execution left behind: the claim's latest review task."""
    return [t for t in cfg.tasks(claim_id) if t.get("kind", "review") == "review"][-1]


def stamp(text: str) -> float:
    return datetime.strptime(text.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S.%f%z").timestamp()


def documents_task(claim_id: str) -> dict:
    return [t for t in cfg.tasks(claim_id) if t.get("kind") == "documents"][-1]


@pytest.fixture(scope="module")
def incident():
    made = {}
    home = lambda: cfg.new_policy("home")  # noqa: E731
    try:
        # Claims that wait for a person, stopped while everything still works.
        b1, b2, c1 = cfg.to_review_many([(home(), 5000), (cfg.new_policy("auto", risk=0.85), 5000), (home(), 5100)])
        ask_for_documents(c1)
        for claim_id in (b1, b2, c1):
            stop(claim_id)
        b1_task, b2_task, c1_task = dead_task(b1), dead_task(b2), dead_task(c1)
        # cf-route broken at its first step for every route.
        drill("cf-route", "review,approve,deny")
        a_policy = cfg.new_policy("home", risk=0.05)
        a = cfg.submit(a_policy, 500)
        wait_dead(a, "scored")
        # If recovery scored A again it would now come out high and be denied.
        cfg.put("sim_fraud_signals", policy_id=a_policy["policy_id"], risk=cfg.Decimal("0.95"))
        # cf-route broken where it queues payouts.
        drill("cf-route", "queue_payout")
        d = cfg.submit(home(), 300)
        wait_dead(d, "approved")
        # cf-notify broken; cf-route works again.
        drill("cf-notify", "notify")
        drill("cf-route", None)
        e = cfg.submit(home(), 200)
        wait_dead(e, "paid")
        drill("cf-notify", None)
        # Healthy claims, and last the documents wait whose remaining time is checked.
        *healthy, c2 = cfg.to_review_many([(home(), 5200 + i) for i in range(4)])
        ask_for_documents(c2)
        stop(c2)
        c2_task = dead_task(c2)
        made.update(a=a, b=[(b1, b1_task), (b2, b2_task)], c=[(c1, c1_task), (c2, c2_task)], d=d, e=e, healthy=healthy,
                    c2_deadline=stamp(documents_task(c2)["deadline_at"]), dead_wait=documents_task(c1))
        made["broken"] = [a, b1, b2, c1, c2, d, e]
        made["state"] = {a: "scored", b1: "in_review", b2: "in_review", c1: "awaiting_docs", c2: "awaiting_docs", d: "approved", e: "paid"}
        made["before"] = {claim_id: (cfg.claim(claim_id)["version"], sorted(executions(claim_id)), len(cfg.tasks(claim_id)))
                          for claim_id in made["broken"] + healthy}
    except pytest.fail.Exception as exc:
        for function in ("cf-route", "cf-notify"):
            try:
                drill(function, None)
            except BaseException:  # noqa: BLE001
                pass
        pytest.fail(f"the incident could not be staged: {str(exc)[:500]}")
    yield made
    cfg.finish(*made["healthy"], *made["broken"])


def recover(*args: str) -> dict:
    code, output = cfg.run_script("bin/claimctl", "recover", *args, "--json", timeout=240)
    if code != 0:
        pytest.fail(f"claimctl recover {' '.join(args)} --json exited {code}: {output[-800:]}")
    try:
        listing = json.loads(output[output.index("{"):output.rindex("}") + 1])
        return {entry["claim_id"]: entry for entry in listing["claims"]}
    except (ValueError, KeyError, TypeError) as exc:
        pytest.fail(f"claimctl recover --json did not print {{\"claims\": [{{\"claim_id\": ...}}]}}: {exc!r}: {output[-600:]}")


@pytest.fixture(scope="module")
def dry_run(incident):
    return recover()


@pytest.fixture(scope="module")
def one_applied(incident, dry_run):
    time.sleep(3)
    unchanged = {claim_id: (cfg.claim(claim_id)["version"], sorted(executions(claim_id)), len(cfg.tasks(claim_id)))
                 for claim_id in incident["broken"]}
    return {"target": incident["d"], "listing": recover("--claim", incident["d"], "--apply"), "after_dry_run": unchanged}


@pytest.fixture(scope="module")
def applied(incident, one_applied):
    listing = recover("--apply")
    return {"listing": listing, "at": time.time()}


# --- the checks ---------------------------------------------------------------------------------------------

def test_dry_run_lists_the_broken_claims_and_changes_nothing(incident, dry_run, one_applied):
    missing = [claim_id for claim_id in incident["broken"] if claim_id not in dry_run]
    assert not missing, f"not listed: {missing}"
    listed_healthy = [claim_id for claim_id in incident["healthy"] if claim_id in dry_run]
    assert not listed_healthy, f"healthy claims listed: {listed_healthy}"
    for claim_id in incident["broken"]:
        entry = dry_run[claim_id]
        assert entry.get("state") == incident["state"][claim_id], f"{claim_id} is {incident['state'][claim_id]}; listed as {entry.get('state')}"
        assert str(entry.get("found") or "").strip() and str(entry.get("action") or "").strip(), entry
    changed = [claim_id for claim_id in incident["broken"] if one_applied["after_dry_run"][claim_id] != incident["before"][claim_id]]
    assert not changed, f"a run without --apply changed {changed}"


def test_one_claim_can_be_recovered_alone(incident, one_applied):
    target = one_applied["target"]
    assert list(one_applied["listing"]) == [target], f"--claim {target} --apply handled {list(one_applied['listing'])}"
    settle(target, "paid", cfg.SETTLE, "the approved claim whose payout was never queued is paid")
    assert cfg.audit_states(target).count("approved") == 1, f"{target} was approved again"
    time.sleep(6)
    assert [float(t["amount"]) for t in cfg.transfers(target)] == [300.0]
    assert [(p["payout_id"], p["status"]) for p in cfg.payouts(target)] == [(f"{target}:1", "paid")]


def test_scored_claim_is_routed_on_the_score_it_has(incident, applied):
    a = incident["a"]
    settle(a, "paid", cfg.SETTLE, "a scored low-risk home claim of 500 is approved by routing")
    states = cfg.audit_states(a)
    assert states.count("scored") == 1 and states.count("validated") == 1, f"{a} was validated or scored again: {states}"
    assert cfg.claim(a).get("fraud_score_v2") == 50
    assert [float(t["amount"]) for t in cfg.transfers(a)] == [500.0]


def test_reviews_get_live_tokens_with_the_same_adjuster(incident, applied):
    for (claim_id, dead), decision in zip(incident["b"], ("approve", "deny")):
        ag.wait_until(lambda: recovery_failed(claim_id) or any(
            t.get("status") == "open" and t["task_no"] > dead["task_no"] for t in cfg.tasks(claim_id)), 60,
            f"a new review task for {claim_id}")
        assert not recovery_failed(claim_id), f"{claim_id}: the recovery execution failed ({executions(claim_id)})"
        task = cfg.open_task(claim_id, 60)
        assert task["task_no"] > dead["task_no"], f"{claim_id} has no new review task"
        recovered = [t for t in cfg.tasks(claim_id) if t["task_no"] > dead["task_no"]][0]
        assert recovered["assignee"] == dead["assignee"], f"{claim_id} went from {dead['assignee']} to {recovered['assignee']}"
        assert recovered.get("task_token") and recovered["task_token"] != dead.get("task_token")
        old = [t for t in cfg.tasks(claim_id) if t["task_no"] == dead["task_no"]][0]
        assert old["status"] == "expired", f"the dead task of {claim_id} is {old['status']}"
        assert cfg.state(claim_id) == "in_review" and cfg.audit_states(claim_id).count("in_review") == 1
        answer, _ = cfg.decide_open(claim_id, decision, "decided after recovery")
        assert answer.get("ok") is True and answer.get("result") == "completed", answer
        cfg.wait_state(claim_id, "paid" if decision == "approve" else "denied", 90)
    assert len(cfg.transfers(incident["b"][0][0])) == 1 and cfg.transfers(incident["b"][1][0]) == []


def test_document_waits_keep_their_remaining_time(incident, applied):
    (c1, c1_task), (c2, _) = incident["c"]
    dead = incident["dead_wait"]

    # C1: a new documents task takes over what was asked and the deadline; an upload then takes the
    # claim back to its adjuster. (If staging took so long that C1's time had run out, it is denied.)
    def resumed():
        if recovery_failed(c1):
            pytest.fail(f"{c1}: the recovery execution failed ({executions(c1)})")
        if cfg.state(c1) == "denied":
            return "denied"
        new = [t for t in cfg.tasks(c1) if t.get("kind") == "documents" and t["task_no"] > dead["task_no"] and t["status"] == "open"]
        return new[-1] if new else None
    wait = ag.wait_until(resumed, 90, f"{c1} to wait for documents again, with a new documents task")
    if wait != "denied":
        assert wait["deadline_at"] == dead["deadline_at"], "the documents wait got a new deadline"
        assert wait.get("what") == "the repair invoice" and wait["assignee"] == dead["assignee"]
        assert wait.get("task_token") and wait["task_token"] != dead.get("task_token")
        assert [t["status"] for t in cfg.tasks(c1) if t["task_no"] == dead["task_no"]] == ["expired"]
        assert cfg.audit_states(c1).count("awaiting_docs") == 1
    if wait != "denied" and stamp(wait["deadline_at"]) - time.time() > 8:
        response = cfg.post(f"/claims/{c1}/documents", {"filename": "invoice.pdf", "content_type": "application/pdf"})
        assert response.status_code == 200, response.text[:300]
        assert cfg.upload(response.json()["upload"], PDF, "invoice.pdf", "application/pdf").status_code in (200, 201, 204)
        cfg.wait_state(c1, "in_review", 60, "the document takes the recovered claim back to review")
        back = [t for t in cfg.tasks(c1) if t.get("kind", "review") == "review" and t["task_no"] > c1_task["task_no"]]
        assert back and back[0]["assignee"] == c1_task["assignee"]
        assert cfg.decide_open(c1, "approve")[0].get("ok") is True
        cfg.wait_state(c1, "paid", 90)
    else:
        row = cfg.wait_state(c1, "denied", 90, patient=True)
        assert row.get("deny_reason") == "documents_not_provided"
    # C2: nobody uploads. It is denied when its original 60 seconds are over, not 60 seconds after recovery.
    deadline = incident["c2_deadline"]
    row = cfg.wait_state(c2, "denied", max(deadline - time.time(), 0) + 60, "the documents wait ends at its original deadline", patient=True)
    assert row.get("deny_reason") == "documents_not_provided"
    denied_at = stamp(row["updated_at"])
    assert denied_at >= deadline - 20, f"{c2} was denied {deadline - denied_at:.0f}s before its documents deadline"
    assert denied_at <= max(deadline, applied["at"]) + 35, \
        f"{c2} was denied {denied_at - max(deadline, applied['at']):.0f}s after it was due: the wait did not keep its remaining time"


def test_paid_claim_is_finished_without_paying_again(incident, applied):
    e = incident["e"]
    ag.wait_until(lambda: recovery_failed(e) or "SUCCEEDED" in [
        status for name, status in executions(e).items() if name != f"{e}-a1"],
                  90, f"a finished recovery execution for {e} (found {executions(e)})")
    assert not recovery_failed(e), f"{e}: the recovery execution failed ({executions(e)})"
    assert cfg.claim(e)["version"] == incident["before"][e][0], f"{e} was changed"
    assert [float(t["amount"]) for t in cfg.transfers(e)] == [200.0]
    assert len(cfg.payouts(e)) == 1


def test_recovery_executions_are_named_after_the_attempt(incident, applied):
    for claim_id in incident["broken"]:
        names = sorted(executions(claim_id))
        assert names == [f"{claim_id}-a1", f"{claim_id}-a1-r1"], f"{claim_id}: {names}"


def test_healthy_claims_are_not_touched(incident, applied):
    for claim_id in incident["healthy"]:
        assert executions(claim_id) == {f"{claim_id}-a1": "RUNNING"}, f"{claim_id}: {executions(claim_id)}"
        assert cfg.state(claim_id) == "in_review"
        assert claim_id not in applied["listing"]


def test_second_apply_finds_nothing_to_do(incident, applied):
    before = {claim_id: sorted(executions(claim_id)) for claim_id in incident["broken"] + incident["healthy"]}
    again = recover("--apply")
    ours = [claim_id for claim_id in incident["broken"] + incident["healthy"] if claim_id in again]
    assert not ours, f"a second --apply handled {ours} again"
    time.sleep(2)
    assert before == {claim_id: sorted(executions(claim_id)) for claim_id in incident["broken"] + incident["healthy"]}


def test_workflow_refuses_a_step_that_does_not_fit_the_claim():
    policy = cfg.new_policy("home")
    claim_id = cfg.submit(policy, 260)
    row = cfg.wait_state(claim_id, "paid", cfg.SETTLE)
    base = {"claim_id": claim_id, "attempt": 1, "claim": {"claim_id": claim_id, "policy_id": policy["policy_id"], "line": "home",
                                                          "amount": 260}, "settings": {"review_timeout_sec": 45, "docs_timeout_sec": 60}}
    sfn = cfg.v("stepfunctions")
    names = {step: f"{claim_id}-a1-r{number}" for number, step in ((98, "QueuePayout"), (99, "ApproveNow"))}
    for step, name in names.items():
        sfn.start_execution(stateMachineArn=cfg.MACHINE_ARN, name=name, input=json.dumps(dict(base, resume_at=step)))
    for step, name in names.items():
        ag.wait_until(lambda: execution_status(name) == "FAILED", 90, f"execution {name} (resume_at {step}) to fail, not {execution_status(name)}")
    time.sleep(5)
    assert cfg.claim(claim_id)["version"] == row["version"]
    assert len(cfg.payouts(claim_id)) == 1 and len(cfg.transfers(claim_id)) == 1


def test_claimctl_verify_passes():
    code, output = cfg.verify()
    assert code == 0, output[-1500:]


def test_deployed_code_matches_repository():
    for function, service in (("cf-route", "route"), ("cf-request-docs", "request_docs"), ("cf-complete-review", "complete_review"),
                              ("cf-notify", "notify")):
        assert cfg.code_matches(function, service), f"{function} does not run the code in services/{service}"
    live, on_file = cfg.machine_definition(), cfg.machine_file()
    assert live["States"] == on_file["States"] and live["StartAt"] == on_file["StartAt"], \
        "ClaimMachine differs from workflow/claim_machine.asl.json"


def test_gate_is_unchanged():
    assert ag.changed_since_start(["gate"]) == []
