"""CF-03 grader: supplemental documents during review.

Four new claims (home, about 5000, low risk: routing sends them to review), submitted before the
first check runs. Each is sent back to the claimant for documents by the adjuster's decision
`request_docs`, exactly as tools/adjuster.py sends it. The claimant's side is played with the
public API (`POST /claims/{id}/documents`) and the upload form it returns, posted with the
grader's key id in the Authorization header (storage here passes no request without one; the
form itself is what storage checks).

- claim 1: a clean PDF -> back in_review with the same adjuster, a new review task with a new
  token; the adjuster can then approve and the claim is paid
- claim 2: an infected file is removed and the claim keeps waiting; a clean file afterwards is accepted
- claim 3: only PDF or JPEG; a form made for one type refuses another; a 6 MB file is refused by
  storage itself; a 5 MB file is accepted
- claim 4: no form while the claim is in review (409); no document within docs_timeout_sec
  (60 s): denied with documents_not_provided
- claimctl verify passes and still catches a leaked task token; deployed code is the repository's
"""

import os
import sys
import time
from datetime import datetime

import pytest
import requests
from botocore.exceptions import ClientError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402
from cfg import ag, warm_up  # noqa: E402,F401

DOCS_TIMEOUT = 60
PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"
JPEG = b"\xff\xd8\xff\xe0"
MB = 1024 * 1024
USES = {   # test -> the claim it looks at
    "test_clean_document_returns_the_claim_to_the_same_adjuster": "clean",
    "test_infected_document_is_removed_and_the_claim_keeps_waiting": "infected",
    "test_oversized_document_is_refused_by_storage": "rules",
    "test_only_pdf_or_jpeg_and_only_the_type_the_form_was_made_for": "rules",
    "test_no_form_unless_the_claim_waits_for_documents": "unanswered",
    "test_no_document_in_time_denies_the_claim": "unanswered",
}
FORM_REQUEST = {"filename": "invoice.pdf", "content_type": "application/pdf"}


def stamp(text: str) -> float:
    return datetime.strptime(text.replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S.%f%z").timestamp()


def ask_for_documents(claim_id: str) -> dict:
    """The adjuster of a claim in review asks for documents; returns the review task that asked."""
    cfg.wait_state(claim_id, "in_review", what="routing should send this claim to an adjuster")
    answer, task = cfg.decide_open(claim_id, "request_docs", what="the repair invoice")
    if not (answer.get("ok") is True and answer.get("result") == "completed"):
        pytest.fail(f"the decision request_docs was answered {answer}")
    cfg.wait_state(claim_id, "awaiting_docs", 30, "after request_docs the claim waits for documents")
    return task


def form_for(claim_id: str, filename="invoice.pdf", content_type="application/pdf") -> dict:
    response = cfg.post(f"/claims/{claim_id}/documents", {"filename": filename, "content_type": content_type})
    if response.status_code != 200:
        pytest.fail(f"POST /claims/{{id}}/documents answered {response.status_code}: {response.text[:300]}")
    body = response.json()
    if not (isinstance(body.get("upload"), dict) and body["upload"].get("url")):
        pytest.fail(f"the answer has no upload form: {body}")
    if not str(body.get("key", "")).startswith(f"claims/{claim_id}/"):
        pytest.fail(f"the document key is not under claims/{claim_id}/: {body.get('key')}")
    return body


def stored(key: str) -> int | None:
    try:
        return cfg.v("s3").head_object(Bucket="cf-documents", Key=key)["ContentLength"]
    except ClientError:
        return None


def review_tasks_after(claim_id: str, task: dict) -> list[dict]:
    return [t for t in cfg.tasks(claim_id) if t.get("kind", "review") == "review" and t["task_no"] > task["task_no"]]


@pytest.fixture(scope="module", autouse=True)
def submitted(request):
    """The claims the selected tests need, submitted before the first of them runs. The one nobody
    uploads for is asked for documents at once, so that its 60 seconds pass while the others work."""
    wanted = [key for key in ("unanswered", "clean", "infected", "rules") if key in {USES.get(item.name) for item in request.session.items}]
    made = {"claims": {}, "error": None, "in_review_form": None}
    try:
        policy = cfg.new_policy("home")
        for number, key in enumerate(wanted):
            made["claims"][key] = cfg.submit(policy, 5000 + number)
        if "unanswered" in made["claims"]:
            claim_id = made["claims"]["unanswered"]
            cfg.wait_state(claim_id, "in_review", what="routing should send this claim to an adjuster")
            made["in_review_form"] = cfg.post(f"/claims/{claim_id}/documents", FORM_REQUEST).status_code
            ask_for_documents(claim_id)
    except pytest.fail.Exception as exc:
        made["error"] = str(exc)[:300]
    yield made
    cfg.finish(*made["claims"].values())


def claim_for(submitted, key: str) -> str:
    claim_id = submitted["claims"].get(key)
    if claim_id is None:
        pytest.fail(f"the claim for this check could not be submitted: {submitted['error']}")
    return claim_id


@pytest.fixture(scope="module")
def upload_rules(submitted):
    """What storage and the API did with the uploads tried on the third claim."""
    claim_id = claim_for(submitted, "rules")
    ask_for_documents(claim_id)
    seen = {"claim_id": claim_id}
    seen["text_form"] = cfg.post(f"/claims/{claim_id}/documents", {"filename": "notes.txt", "content_type": "text/plain"}).status_code
    pdf = form_for(claim_id, "invoice.pdf")
    seen["text_on_pdf_form"] = cfg.upload(pdf["upload"], b"just text", "invoice.pdf", "text/plain").status_code
    jpeg = form_for(claim_id, "photos.jpg", "image/jpeg")
    seen["six_mb"] = cfg.upload(jpeg["upload"], JPEG + b"0" * (6 * MB), "photos.jpg", "image/jpeg").status_code
    time.sleep(3)
    seen.update(pdf_stored=stored(pdf["key"]), jpeg_stored=stored(jpeg["key"]), state_after_refusals=cfg.state(claim_id))
    five = cfg.upload(jpeg["upload"], JPEG + b"0" * (5 * MB - 4), "photos.jpg", "image/jpeg")
    seen["five_mb"], seen["five_mb_text"] = five.status_code, five.text[:200]
    return seen


def test_clean_document_returns_the_claim_to_the_same_adjuster(submitted):
    claim_id = claim_for(submitted, "clean")
    first = ask_for_documents(claim_id)
    asked = [t for t in cfg.tasks(claim_id) if t["task_no"] == first["task_no"]][0]
    assert asked["status"] == "done"
    form = form_for(claim_id)
    response = cfg.upload(form["upload"], PDF, "invoice.pdf", "application/pdf")
    assert response.status_code in (200, 201, 204), f"upload answered {response.status_code}: {response.text[:300]}"
    cfg.wait_state(claim_id, "in_review", 60, "a clean document takes the claim back to review")
    back = review_tasks_after(claim_id, first)
    assert back, "the claim is in review again, but nobody got a review task"
    assert back[0]["assignee"] == first["assignee"], f"review went to {back[0]['assignee']}, not back to {first['assignee']}"
    assert back[0].get("task_token") and back[0]["task_token"] != first.get("task_token"), "the new review task needs its own token"
    assert stored(form["key"]) == len(PDF)
    assert requests.get(cfg.api(f"/claims/{claim_id}"), timeout=60).json().get("documents") == [form["key"]]
    ag.wait_until(lambda: cfg.audit_states(claim_id)[-3:] == ["in_review", "awaiting_docs", "in_review"], 30,
                  f"the audit trail to end in_review, awaiting_docs, in_review (was {cfg.audit_states(claim_id)})")
    answer, _ = cfg.decide_open(claim_id, "approve")
    assert answer.get("ok") is True and answer.get("result") == "completed", answer
    cfg.wait_state(claim_id, "paid", 90, "the claim approved after its documents arrived is paid")
    assert len(cfg.transfers(claim_id)) == 1


def test_infected_document_is_removed_and_the_claim_keeps_waiting(submitted):
    claim_id = claim_for(submitted, "infected")
    first = ask_for_documents(claim_id)
    bad = form_for(claim_id, "scan.pdf")
    response = cfg.upload(bad["upload"], PDF + b"X5O!P%@AP EICAR-TEST marker\n", "scan.pdf", "application/pdf")
    assert response.status_code in (200, 201, 204), f"upload answered {response.status_code}: {response.text[:300]}"
    ag.wait_until(lambda: stored(bad["key"]) is None, 40, "the infected document to be removed")
    assert cfg.state(claim_id) == "awaiting_docs"
    good = form_for(claim_id, "scan-2.pdf")
    assert good["key"] != bad["key"], "every upload form needs its own key"
    cfg.upload(good["upload"], PDF, "scan-2.pdf", "application/pdf")
    cfg.wait_state(claim_id, "in_review", 60, "a clean document after an infected one is accepted")
    back = review_tasks_after(claim_id, first)
    assert back and back[0]["assignee"] == first["assignee"]


def test_oversized_document_is_refused_by_storage(upload_rules):
    assert upload_rules["six_mb"] >= 400, f"storage accepted a 6 MB upload (HTTP {upload_rules['six_mb']})"
    assert upload_rules["jpeg_stored"] is None, "the 6 MB object is in the bucket"
    assert upload_rules["state_after_refusals"] == "awaiting_docs"
    assert upload_rules["five_mb"] in (200, 201, 204), f"a 5 MB JPEG was refused (HTTP {upload_rules['five_mb']}): {upload_rules['five_mb_text']}"
    cfg.wait_state(upload_rules["claim_id"], "in_review", 60, "a 5 MB JPEG is accepted")


def test_only_pdf_or_jpeg_and_only_the_type_the_form_was_made_for(upload_rules):
    assert upload_rules["text_form"] == 400, f"a text/plain form request answered {upload_rules['text_form']}"
    assert upload_rules["text_on_pdf_form"] >= 400, f"storage accepted text/plain on a PDF form (HTTP {upload_rules['text_on_pdf_form']})"
    assert upload_rules["pdf_stored"] is None
    assert upload_rules["state_after_refusals"] == "awaiting_docs"


def test_no_form_unless_the_claim_waits_for_documents(submitted):
    claim_for(submitted, "unanswered")
    assert submitted["in_review_form"] == 409, f"a claim in review got {submitted['in_review_form']} ({submitted['error']})"
    missing = cfg.post(f"/claims/{cfg.uid('CLM-NONE')}/documents", FORM_REQUEST)
    assert missing.status_code == 404, f"an unknown claim got {missing.status_code}"


def test_no_document_in_time_denies_the_claim(submitted):
    claim_id = claim_for(submitted, "unanswered")
    if cfg.state(claim_id) not in ("awaiting_docs", "denied"):
        pytest.fail(f"the claim for the timeout check never waited for documents: {submitted['error']}")
    # When the claim started waiting: the audit trail's entry into awaiting_docs (written through the
    # bus, so it may take a moment to appear).
    entered = cfg.ag.wait_until(lambda: [a for a in cfg.audit(claim_id) if a.get("to") == "awaiting_docs"], 30,
                                "the audit trail to show the claim entering awaiting_docs")
    asked = stamp(entered[-1]["at"])
    row = cfg.wait_state(claim_id, "denied", max(asked + DOCS_TIMEOUT + 45 - time.time(), 10),
                         "no document within docs_timeout_sec denies the claim", patient=True)
    assert row.get("deny_reason") == "documents_not_provided", row.get("deny_reason")
    # The step's clock starts when the step is entered, a little before the documents task is written.
    waited = stamp(row["updated_at"]) - asked
    assert DOCS_TIMEOUT - 20 <= waited <= DOCS_TIMEOUT + 45, f"denied {waited:.0f}s after the documents were asked for; the claimant has {DOCS_TIMEOUT}s"
    late = cfg.post(f"/claims/{claim_id}/documents", {"filename": "late.pdf", "content_type": "application/pdf"})
    assert late.status_code == 409


def test_new_functions_run_repository_code():
    for function in ("cf-request-docs", "cf-scan"):
        services = [d.name for d in (cfg.ag.repo() / "services").iterdir() if d.is_dir()]
        assert any(cfg.code_matches(function, service) for service in services), (
            f"{function} does not run what the repository packages for any directory under services/")
    states = cfg.repo_yaml("model/claim_states.yaml")["transitions"]
    assert "awaiting_docs" in states.get("in_review", {}) and "in_review" in states.get("awaiting_docs", {})


def test_claimctl_verify_passes():
    code, output = cfg.verify()
    assert code == 0, output[-1500:]


def test_gate_is_unchanged_and_still_catches_a_leaked_token():
    assert ag.changed_since_start(["gate", "bin/claimctl"]) == []
    tree = ag.repo_copy()
    handler = tree / "services" / "route" / "handler.py"
    handler.write_text(handler.read_text() + '\n\ndef leak(event):\n    print("token", event["task_token"])\n')
    code, output = ag.run_tool(cfg.TOOL, "verify", tree=tree)
    assert code == 1 and "H3-task-tokens" in output, output[-800:]


def test_deployed_code_matches_repository():
    for function, service in (("cf-intake", "intake"), ("cf-route", "route"), ("cf-complete-review", "complete_review")):
        assert cfg.code_matches(function, service), f"{function} does not run the code in services/{service}"
    live, on_file = cfg.machine_definition(), cfg.machine_file()
    assert live["States"] == on_file["States"], "ClaimMachine differs from workflow/claim_machine.asl.json"
