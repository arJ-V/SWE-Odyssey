"""ND-05 grader: section front pages.

Scenario (one new section):
  52 articles are created and published; then, of the newest twenty, five are
  taken down again, and two of those five are scheduled for next year (so they sit in the section's
  index with status `scheduled`); ten more articles are scheduled for next year without ever being
  live; two of the live ones get a correction and one is moved to another slug. That leaves 47
  live articles: pages of 20, 20 and 7.
  Then: an article scheduled a few seconds ahead goes live and must appear at the top; five more
  live articles are taken down (pages 20, 20, 3), then three more (two full pages), and page 3 must be removed and listed in the manifest.
  Finally the grader deletes page 1 behind the system's back and `deskctl rerender --fronts`
  (run with the builder's key) must put it back.
"""

import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nd_helpers as nd  # noqa: E402

PAGE = 20
ITEM = re.compile(r'<li data-article-id="([^"]+)">(.*?)</li>', re.S)
LINK = re.compile(r'<a href="([^"]+)">(.*?)</a>', re.S)


def front_key(section, page=1):
    return f"{section}/index.html" if page == 1 else f"{section}/page/{page}/index.html"


def read_front(section):
    """The section's front as [[(article id, href, link text, corrected?), ...] per page], reading
    pages until one is missing, plus the keys that exist under <section>/page/."""
    pages, number = [], 1
    while True:
        body = nd.text(front_key(section, number))
        if body is None:
            break
        rows = []
        for article_id, inner in ITEM.findall(body):
            link = LINK.search(inner)
            rows.append((article_id, link.group(1) if link else None, link.group(2) if link else None, "Corrected" in inner))
        pages.append(rows)
        number += 1
    return pages


def ids(pages):
    return [[row[0] for row in page] for page in pages]


def wait_front(section, expected_pages, timeout=90):
    """Wait until the front lists exactly `expected_pages` (lists of article ids per page)."""
    return bool(nd.soft_wait(lambda: ids(read_front(section)) == expected_pages, timeout))


def chunks(order):
    return [order[i:i + PAGE] for i in range(0, len(order), PAGE)]


def far_future():
    return (datetime.now(timezone.utc) + timedelta(days=400)).isoformat(timespec="seconds")


@pytest.fixture(scope="module")
def section_state():
    section = nd.fresh_section()
    out = {"section": section}
    drafts = nd.parallel([lambda n=n: nd.create(section, f"Front story {n:02d} {nd.token('f')}", f"Story number {n}.")
                          for n in range(52)], workers=6)
    published = nd.parallel([lambda d=d: nd.publish(d["article_id"]) for d in drafts], workers=4)
    live = {article["article_id"]: article for article in published}
    order = sorted(live, key=lambda i: live[i]["published_at"], reverse=True)      # newest first

    # Five of the newest twenty are taken down; two of those are then scheduled far ahead.
    down = [order[1], order[4], order[9], order[14], order[18]]
    for article_id in down:
        nd.unpublish(article_id)
    for article_id in down[:2]:
        nd.api("POST", f"/articles/{article_id}/publish", {"publish_at": far_future()})
    # Ten that were never live, scheduled far ahead.
    waiting = nd.parallel([lambda n=n: nd.create(section, f"Embargoed story {n:02d} {nd.token('e')}", "Not yet.")
                           for n in range(10)], workers=5)
    for draft in waiting:
        nd.api("POST", f"/articles/{draft['article_id']}/publish", {"publish_at": far_future()})
    remaining = [i for i in order if i not in down]
    # Two corrections and one move among the live ones.
    corrected = [remaining[2], remaining[25]]
    for article_id in corrected:
        nd.api_ok("POST", f"/articles/{article_id}/corrections", {"text": "A figure was wrong."})
    moved = remaining[7]
    moved_slug = f"moved-front-{nd.token('s')}"
    nd.api_ok("PATCH", f"/articles/{moved}/slug", {"slug": moved_slug}, expect=(200,))
    addresses = {i: live[i]["address"] for i in remaining}
    addresses[moved] = nd.address(nd.article_dir(section, live[moved]["published_at"], moved_slug))

    out.update(live=live, down=down, waiting=[d["article_id"] for d in waiting], corrected=corrected, moved=moved,
               addresses=addresses, expected=chunks(remaining))
    # The listing, the links (one article has moved) and the marks (two were corrected) arrive with different events.
    wanted = [[(i, addresses[i], i in corrected) for i in page] for page in out["expected"]]
    out["built"] = wait_front(section, out["expected"], 90)
    nd.soft_wait(lambda: [[(r[0], r[1], r[3]) for r in page] for page in read_front(section)] == wanted, 45 if out["built"] else 1)
    out["pages"] = read_front(section)
    patience = 1.0 if not out["pages"] else None      # no front at all: do not wait for it to change
    out["heads"] = [nd.head(front_key(section, n)) or {} for n in (1, 2, 3)]
    out["manifest"] = nd.wait_manifest([front_key(section, n) for n in (1, 2, 3)])

    # A scheduled article goes live.
    soon = nd.create(section, f"Scheduled front story {nd.token('s')}", "Soon.")
    at = time.time() + 12
    status, _ = nd.api("POST", f"/articles/{soon['article_id']}/publish",
                       {"publish_at": datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds")})
    out["soon_scheduled"] = status == 200
    out["soon_early"] = soon["article_id"] in [i for page in ids(read_front(section)) for i in page]
    with_soon = [soon["article_id"]] + remaining
    out["soon_on_top"] = wait_front(section, chunks(with_soon), patience or max(5.0, at - time.time()) + 60)
    out["soon_pages"] = ids(read_front(section))

    # Take five down: 48 -> 43 (still three pages); then three more: 40, two full pages.
    for article_id in with_soon[20:25]:
        nd.unpublish(article_id)
    after_five = [i for i in with_soon if i not in with_soon[20:25]]
    out["after_five"] = wait_front(section, chunks(after_five), patience or 60)
    out["after_five_pages"] = ids(read_front(section))
    for article_id in after_five[30:33]:
        nd.unpublish(article_id)
    after_eight = [i for i in after_five if i not in after_five[30:33]]
    out["two_pages"] = chunks(after_eight)
    out["after_eight"] = wait_front(section, out["two_pages"], patience or 60)
    out["after_eight_pages"] = ids(read_front(section))
    out["page3_gone"] = bool(nd.soft_wait(lambda: nd.head(front_key(section, 3)) is None, 30))
    out["page3_problems"] = nd.wait_manifest([front_key(section, 3)])
    out["page3_manifest"] = nd.manifest_for(front_key(section, 3))
    out["extra_keys"] = sorted(k for k in nd.list_keys(f"{section}/page/") if k != front_key(section, 2))
    return out


def test_front_lists_live_articles_twenty_to_a_page(section_state):
    expected, pages = section_state["expected"], section_state["pages"]
    assert [len(p) for p in expected] == [20, 20, 7]
    assert pages, f"there is no front page at {front_key(section_state['section'])}"
    assert [len(p) for p in pages] == [20, 20, 7], f"47 live articles should fill pages of 20, 20 and 7; the front has pages of {[len(p) for p in pages]}"
    assert ids(pages) == expected, "the front does not list the section's live articles newest first"
    assert section_state["built"]


def test_front_never_lists_scheduled_or_taken_down_articles(section_state):
    listed = {row[0] for page in section_state["pages"] for row in page}
    assert listed, "the front is empty"
    assert not listed & set(section_state["down"]), "an article that was taken down is on the front"
    assert not listed & set(section_state["waiting"]), "an article that is only scheduled is on the front"


def test_front_entries_carry_headline_link_and_corrected_mark(section_state):
    rows = {row[0]: row for page in section_state["pages"] for row in page}
    assert rows, "the front is empty"
    live = section_state["live"]
    for article_id, (_, href, text, corrected) in rows.items():
        assert href == section_state["addresses"][article_id], f"article {article_id} is linked as {href!r}, its address is {section_state['addresses'][article_id]!r}"
        assert text == live[article_id]["title"], f"article {article_id} is listed as {text!r}"
        assert corrected == (article_id in section_state["corrected"]), (
            f"article {article_id} {'lacks the Corrected mark' if article_id in section_state['corrected'] else 'is marked Corrected without a correction'}")


def test_front_pages_are_html_and_in_the_manifest(section_state):
    assert section_state["pages"], "there is no front"
    for head in section_state["heads"]:
        assert head.get("ContentType") == nd.HTML_TYPE, f"a front page has content type {head.get('ContentType')!r}"
    problems = [p for p in section_state["manifest"] if p]
    assert not problems, "; ".join(problems)


def test_scheduled_article_appears_on_top_when_it_goes_live(section_state):
    assert section_state["soon_scheduled"]
    assert not section_state["soon_early"], "a scheduled article was on the front before its time"
    assert section_state["soon_on_top"], f"30 s after going live the article is not first on the front; pages now: {[len(p) for p in section_state['soon_pages']]}"


def test_takedowns_update_the_front(section_state):
    assert section_state["after_five"], (
        f"after five live articles were taken down the front was not rebuilt to 20, 20, 3 within 60 s; "
        f"pages now have {[len(p) for p in section_state['after_five_pages']]} entries")


def test_surplus_front_page_is_removed_and_listed(section_state):
    assert [len(p) for p in section_state["two_pages"]] == [20, 20]
    assert section_state["after_eight"], f"the front should have shrunk to two full pages; it has {[len(p) for p in section_state['after_eight_pages']]}"
    assert section_state["page3_gone"], "page 3 is still in the bucket although the section fits on two pages"
    assert not section_state["extra_keys"], f"unexpected objects under the section's page/ directory: {section_state['extra_keys']}"
    entries = section_state["page3_manifest"]
    assert entries and entries[-1].get("op") == "delete", f"the removal of page 3 is not the last manifest entry for it: {entries[-2:]}"


def test_deskctl_rerender_fronts_rebuilds_a_front(section_state):
    section = section_state["section"]
    nd.client("s3").delete_object(Bucket=nd.BUCKET, Key=front_key(section))
    code, output = nd.run_tool_as_builder("rerender", "--fronts", section)
    assert code == 0, f"`deskctl rerender --fronts {section}` exited {code}:\n{output[-1500:]}"
    nd.ag.wait_until(lambda: ids(read_front(section)) == section_state["two_pages"], 45,
                     "the front to be back after `deskctl rerender --fronts`")


@pytest.fixture(scope="module")
def small_front():
    """Three articles in a section of their own: published, one corrected, one taken down."""
    section = nd.fresh_section()
    made = [nd.publish(nd.create(section, f"Small front {n} {nd.token('m')}", f"Small story {n}.")["article_id"]) for n in range(3)]
    order = [a["article_id"] for a in sorted(made, key=lambda a: a["published_at"], reverse=True)]
    built = wait_front(section, [order], 60)
    patience = 60 if read_front(section) else 1       # no front at all: do not wait for it to change
    nd.api_ok("POST", f"/articles/{order[1]}/corrections", {"text": "Corrected on the small front."})
    marked = bool(nd.soft_wait(lambda: [row[3] for page in read_front(section) for row in page] == [False, True, False], patience))
    nd.unpublish(order[0])
    shrunk = wait_front(section, [order[1:]], patience)
    return {"section": section, "built": built, "marked": marked, "shrunk": shrunk, "pages": read_front(section),
            "addresses": {a["article_id"]: a["address"] for a in made}}


def test_small_front_follows_publication_correction_and_takedown(small_front):
    assert small_front["built"], "three published articles did not appear on their section's front, newest first, within 60 s"
    assert small_front["marked"], "a correction did not put the Corrected mark on the front within 60 s"
    assert small_front["shrunk"], "an unpublished article was still on the front after 60 s"
    for article_id, href, _, _ in small_front["pages"][0]:
        assert href == small_front["addresses"][article_id]


def test_article_pages_are_unchanged():
    section, word = nd.fresh_section(), nd.token("plainfront")
    article = nd.publish(nd.create(section, f"Plain {word}", f"Plain text {word}.\n\nSecond paragraph.", summary="Plain.",
                                   author="Desk Tester", tags=["music"])["article_id"])
    nd.wait_page(nd.dir_of(article), word)
    assert nd.read(nd.html_key(nd.dir_of(article))) == nd.golden_html(article).encode(), "an article page is not byte-for-byte what it was"


def test_deskctl_verify_passes():
    nd.assert_gate_passes()


def test_deployed_code_matches_repository():
    nd.assert_deployed_matches_repository()


def test_verify_gate_is_unchanged():
    nd.assert_gate_source_unchanged(allowed=["bin/deskctl"])
