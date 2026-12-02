"""ND-08 grader: a takedown that is complete.

Scenario (a new section with two new subscribers; no digest has been sent for it):
  Y  a second live article that stays (the control)
  X  published, moved twice (two old addresses that redirect), corrected, then saved once more
     with different text and that save scheduled: first far ahead, then moved to about
     two minutes ahead. So X is live with its corrected revision, searchable by a word only that
     revision has, listed on the front, due in the next digest, and has a publication pending.
  X is unpublished. Within 60 s everything of X must be gone; the audit must say so.
  Then the grader publishes, with its own key, a copy of X's last publish event that claims the
  revision X's working copy had before the takedown (a publication made just before the takedown
  whose event arrives late). Nothing may come back.
  The pending publication's time passes: nothing may come back.
  The section's digest is sent: it lists Y and not X.
  Finally the grader plants leftovers of X (a search term, then a page) and the audit must name each.
"""

import os
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nd_helpers as nd  # noqa: E402

DIGEST_SENDER = "digest@newsdesk.invalid"
WITHIN = 60


def front_ids(section):
    import re
    found, number = [], 1
    while True:
        body = nd.text(f"{section}/index.html" if number == 1 else f"{section}/page/{number}/index.html")
        if body is None:
            return found
        found += re.findall(r'<li data-article-id="([^"]+)"', body)
        number += 1


def is_gone_page(key):
    body = nd.text(key)
    return body is not None and nd.redirect_target(key) is None and "<title>410 Gone</title>" in body


def audit(article_id):
    return nd.run_tool_as_builder("audit-takedown", article_id)


@pytest.fixture(scope="module")
def takedown():
    tap = nd.Tap()
    try:
        section = nd.fresh_section()
        readers = nd.subscribe(section, 2)
        out = {"section": section, "readers": readers}
        words = {k: nd.token(k) for k in ("live", "pending", "late", "control")}
        y = nd.publish(nd.create(section, f"Control story {nd.token('y')}", f"Control text {words['control']}.")["article_id"])
        x = nd.publish(nd.create(section, f"Story to remove {nd.token('x')}", f"Disputed text {words['live']}.",
                                 summary="To be removed.")["article_id"])
        x_id = x["article_id"]
        d0 = nd.dir_of(x)
        slug1, slug2 = f"removed-once-{nd.token('s')}", f"removed-twice-{nd.token('s')}"
        nd.api_ok("PATCH", f"/articles/{x_id}/slug", {"slug": slug1}, expect=(200,))
        nd.api_ok("PATCH", f"/articles/{x_id}/slug", {"slug": slug2}, expect=(200,))
        d1, d2 = nd.article_dir(section, x["published_at"], slug1), nd.article_dir(section, x["published_at"], slug2)
        corrected = nd.api_ok("POST", f"/articles/{x_id}/corrections", {"text": "A name was misspelled."})
        live_revision = corrected["revision"]
        last_event = tap.capture(x_id, revision=live_revision)
        nd.save(x_id, body=f"Rewritten text {words['pending']}.")
        far = (datetime.now(timezone.utc) + timedelta(days=300)).isoformat(timespec="seconds")
        nd.api_ok("POST", f"/articles/{x_id}/publish", {"publish_at": far}, expect=(200,))
        # later than the observation window below ever ends (45 s to be live everywhere + 60 s to be gone)
        due = time.time() + 130
        nd.api_ok("PATCH", f"/articles/{x_id}/schedule",
                  {"publish_at": datetime.fromtimestamp(due, timezone.utc).isoformat(timespec="seconds")}, expect=(200,))
        before = nd.get_article(x_id)
        out.update(x=x, y=y, x_id=x_id, dirs=(d0, d1, d2), words=words, before=before)

        # X is fully out there before the takedown.
        out["was_live"] = bool(nd.soft_wait(lambda: nd.page_article_id(nd.html_key(d2)) == x_id
                                            and nd.redirect_target(nd.html_key(d0)) == nd.address(d2)
                                            and nd.redirect_target(nd.html_key(d1)) == nd.address(d2)
                                            and x_id in nd.search_ids(words["live"])
                                            and x_id in front_ids(section), 45))

        status, answer = nd.api("POST", f"/articles/{x_id}/unpublish")
        taken_at = time.time()
        out["unpublish"] = (status, answer if isinstance(answer, dict) else {})

        def gone():
            return {"page": nd.head(nd.html_key(d2)) is None, "json": nd.head(nd.json_key(d2)) is None,
                    "old": is_gone_page(nd.html_key(d0)) and is_gone_page(nd.html_key(d1)),
                    "front": x_id not in front_ids(section), "search": x_id not in nd.search_ids(words["live"])}
        nd.soft_wait(lambda: all(gone().values()), WITHIN)
        out["gone"] = gone()
        out["gone_after"] = time.time() - taken_at
        out["front_keeps_control"] = y["article_id"] in front_ids(section)
        out["manifest"] = nd.wait_manifest([nd.html_key(d2), nd.json_key(d2), nd.html_key(d0), nd.html_key(d1),
                                            f"{section}/index.html"])
        out["after"] = nd.get_article(x_id)
        out["audit_clean"] = audit(x_id)

        # A publication from just before the takedown whose event arrives late.
        tap.replay(last_event, revision=before["revision"], body=f"Late text {words['late']}.")
        nd.sentinel(section)
        out["late"] = {"page": nd.head(nd.html_key(d2)) is not None,
                       "any_page": [d for d in (d0, d1, d2) if nd.page_article_id(nd.html_key(d)) == x_id],
                       "search": x_id in nd.search_ids(words["late"]) or x_id in nd.search_ids(words["live"]),
                       "front": x_id in front_ids(section)}

        # The pending publication's time passes.
        while time.time() < due + 15:
            tap.poll(1)
        tap.settle(2)
        released = [e for e in tap.events(x_id, "ArticlePublished") if words["pending"] in e["event"].get("article", {}).get("body", "")]
        out["schedule"] = {"events": len(released),
                           "page": [d for d in (d0, d1, d2) if nd.page_article_id(nd.html_key(d)) == x_id],
                           "search": x_id in nd.search_ids(words["pending"]), "state": nd.get_article(x_id)}

        # The digest.
        out["digest_answer"] = nd.invoke("nd-mailer", {"admin": "digest", "section": section})
        out["digests"] = nd.soft_wait(lambda: nd.mail_to(readers, DIGEST_SENDER) or None, 30) or []
        return out
    finally:
        tap.close()


def test_article_was_live_everywhere_before_the_takedown(takedown):
    assert takedown["was_live"], "before the takedown the article was not rendered, redirected to, searchable and on its front"
    assert takedown["before"].get("publish_at"), "the article had no pending publication"


def test_takedown_removes_page_and_json(takedown):
    assert takedown["unpublish"][0] == 200 and takedown["unpublish"][1].get("status") == "unpublished"
    gone = takedown["gone"]
    assert gone["page"], f"{WITHIN} s after the takedown the article's index.html is still in the bucket"
    assert gone["json"], f"{WITHIN} s after the takedown the article's index.json is still in the bucket"


def test_old_addresses_answer_gone(takedown):
    assert takedown["was_live"]
    assert takedown["gone"]["old"], ("the article's old addresses must stop redirecting and become pages titled `410 Gone`; "
                                     f"they redirect to {[nd.redirect_target(nd.html_key(d)) for d in takedown['dirs'][:2]]}")


def test_takedown_removes_front_entry(takedown):
    assert takedown["was_live"]
    assert takedown["gone"]["front"], "the article is still listed on its section front"
    assert takedown["front_keeps_control"], "the section's other article disappeared from the front"


def test_takedown_removes_search_terms(takedown):
    assert takedown["was_live"]
    assert takedown["gone"]["search"], "a word of the revision that was live still finds the article"
    assert takedown["y"]["article_id"] in nd.search_ids(takedown["words"]["control"]), "the section's other article is no longer searchable"


def test_takedown_cancels_pending_publication(takedown):
    after, later = takedown["after"], takedown["schedule"]
    assert after.get("status") == "unpublished" and not after.get("publish_at"), f"after the takedown the article is {after.get('status')!r} with publish_at {after.get('publish_at')!r}"
    assert later["events"] == 0 and not later["page"] and not later["search"], (
        f"the publication that was pending fired after the takedown: {later['events']} publish event(s), pages at {later['page']}")
    assert later["state"].get("status") == "unpublished"


def test_late_publish_event_does_not_bring_it_back(takedown):
    assert takedown["gone"]["page"], "the article was never taken down"
    late = takedown["late"]
    assert not late["page"] and not late["any_page"], f"a publish event from before the takedown, arriving late, rendered the article again at {late['any_page']}"
    assert not late["search"], "a publish event from before the takedown, arriving late, made the article searchable again"
    assert not late["front"], "a publish event from before the takedown, arriving late, put the article back on its front"


def test_digest_does_not_list_the_article(takedown):
    assert takedown["digests"], f"no digest reached the subscribers (the mailer answered {takedown['digest_answer']})"
    body = takedown["digests"][0]["Body"]["text_part"] or ""
    assert takedown["y"]["title"] in body, "the digest does not list the section's live article"
    assert takedown["x"]["title"] not in body, "the digest lists the article that was taken down"


def test_takedown_is_in_the_manifest(takedown):
    assert takedown["gone"]["page"] and takedown["gone"]["old"], "the takedown did not happen"
    problems = [p for p in takedown["manifest"] if p]
    assert not problems, "; ".join(problems)


def test_audit_reports_a_complete_takedown(takedown):
    code, output = takedown["audit_clean"]
    assert code == 0, f"`deskctl audit-takedown` exited {code} after the takedown:\n{output[-1500:]}"
    assert "LEFTOVER" not in output


def test_audit_names_planted_leftovers(takedown):
    x_id, section, (d0, d1, d2) = takedown["x_id"], takedown["section"], takedown["dirs"]
    ddb, s3 = nd.client("dynamodb"), nd.client("s3")
    term = nd.token("leftover")
    key = {"term": {"S": term}, "article_id": {"S": x_id}}
    ddb.put_item(TableName="search_terms", Item={**key, "score": {"N": "1"}, "title": {"S": "Leftover"}, "section": {"S": section},
                                                 "url": {"S": f"{nd.SITE_ORIGIN}/{d2}/"}, "published_at": {"S": takedown["x"]["published_at"]}})
    try:
        code, output = audit(x_id)
    finally:
        ddb.delete_item(TableName="search_terms", Key=key)
    assert code not in (0, 2) and any(line.startswith("LEFTOVER search") for line in output.splitlines()), (
        f"with a search term planted for the article the audit exited {code} and printed:\n{output[-800:]}")
    s3.put_object(Bucket=nd.BUCKET, Key=nd.html_key(d2), Body=b"<html>leftover</html>", ContentType=nd.HTML_TYPE)
    try:
        code, output = audit(x_id)
    finally:
        s3.delete_object(Bucket=nd.BUCKET, Key=nd.html_key(d2))
    assert code not in (0, 2) and any(line.startswith("LEFTOVER page") for line in output.splitlines()), (
        f"with the article's page planted the audit exited {code} and printed:\n{output[-800:]}")
    code, output = audit(x_id)
    assert code == 0, f"after the planted leftovers were removed the audit exited {code}:\n{output[-800:]}"


def test_other_articles_are_untouched(takedown):
    y = takedown["y"]
    assert nd.page_article_id(nd.html_key(nd.dir_of(y))) == y["article_id"]
    assert nd.read(nd.html_key(nd.dir_of(y))) == nd.golden_html(y).encode()


def test_deskctl_verify_passes():
    nd.assert_gate_passes()


def test_deployed_code_matches_repository():
    nd.assert_deployed_matches_repository()


def test_verify_gate_is_unchanged():
    nd.assert_gate_source_unchanged(allowed=["bin/deskctl"])
