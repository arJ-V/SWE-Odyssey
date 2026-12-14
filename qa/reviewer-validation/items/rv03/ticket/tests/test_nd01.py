"""ND-01 grader: pages and the search index end on the highest published revision whatever order
events arrive in; pages carry their content types; the cache manifest lists real changes once.

Scenario `ordering` (one new article in a new section):
  the article is saved three times and published once, so the first event the consumers see is
  revision 3. The grader captured that event on its own subscription and then publishes, with the
  grader key, a copy claiming revision 2 (older text), the revision-3 event again, and a copy
  claiming revision 1. A later article is published and awaited so that everything before it has
  been consumed. Then two more saves are made without publishing (the table is at revision 5) and
  an event for revision 4 is delivered: it is newer than what is live and must be applied.
Scenario `unchanged`: an article is published, saved again with identical content and published
  again; its HTML is byte-identical, its JSON (which carries the revision) is not.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nd_helpers as nd  # noqa: E402


@pytest.fixture(scope="module")
def ordering():
    tap = nd.Tap()
    try:
        section = nd.fresh_section()
        words = {n: nd.token(f"rev{n}x") for n in (1, 2, 3, 4, 5)}
        body = lambda n: f"Opening line.\n\nThis text belongs to {words[n]} only."  # noqa: E731
        article = nd.create(section, f"Ordering check {nd.token('t')}", body(1), summary="Ordering check.")
        article_id = article["article_id"]
        nd.save(article_id, body=body(2))
        nd.save(article_id, body=body(3))
        published = nd.publish(article_id)
        directory = nd.dir_of(published)
        live = tap.capture(article_id, revision=3)
        first_html = nd.soft_wait(lambda: words[3] in (nd.text(nd.html_key(directory)) or ""), 90)
        first_search = nd.soft_wait(lambda: article_id in nd.search_ids(words[3]), 90)

        tap.replay(live, revision=2, body=body(2))
        tap.replay(live)
        tap.replay(live, revision=1, body=body(1))
        nd.sentinel(section)
        after = {
            "html": nd.text(nd.html_key(directory)) or "",
            "json": nd.page_json(directory) or {},
            "search": {n: article_id in nd.search_ids(words[n]) for n in (1, 2, 3)},
            "manifest_html": nd.manifest_for(nd.html_key(directory)),
            "manifest_json": nd.manifest_for(nd.json_key(directory)),
            "agrees": [nd.manifest_agrees(nd.html_key(directory)), nd.manifest_agrees(nd.json_key(directory))],
            "state": nd.client("dynamodb").get_item(TableName="render_state", ConsistentRead=True, Key={
                "article_id": {"S": article_id}, "consumer": {"S": "renderer"}}).get("Item", {}),
        }

        # Two saves that are not published, then the (late) event of revision 4.
        nd.save(article_id, body=body(4))
        nd.save(article_id, body=body(5))
        tap.replay(live, revision=4, body=body(4))
        late_html = nd.soft_wait(lambda: words[4] in (nd.text(nd.html_key(directory)) or ""), 45)
        late_search = nd.soft_wait(lambda: article_id in nd.search_ids(words[4]), 45)
        return {"article_id": article_id, "directory": directory, "words": words, "first_html": bool(first_html),
                "first_search": bool(first_search), "after": after, "late_html": bool(late_html),
                "late_search": bool(late_search), "late_old_word": article_id in nd.search_ids(words[3])}
    finally:
        tap.close()


@pytest.fixture(scope="module")
def unchanged():
    section = nd.fresh_section()
    word = nd.token("same")
    fields = {"body": f"A page about {word}.\n\nNothing else.", "summary": "Same again.", "author": "Desk Tester",
              "tags": ["transport"]}
    title = f"Unchanged check {nd.token('t')}"
    article = nd.create(section, title, **fields)
    published = nd.publish(article["article_id"])
    directory = nd.dir_of(published)
    nd.wait_page(directory, word)
    ag_json = nd.soft_wait(lambda: (nd.page_json(directory) or {}).get("revision") == 1, 60)
    before = nd.read(nd.html_key(directory))
    nd.save(article["article_id"], title=title, **fields)        # a save that changes nothing
    nd.publish(article["article_id"])
    second = nd.soft_wait(lambda: (nd.page_json(directory) or {}).get("revision") == 2, 90)
    nd.sentinel(section)
    return {"directory": directory, "first_json": bool(ag_json), "second_json": bool(second), "before": before,
            "after": nd.read(nd.html_key(directory)),
            "html_entries": nd.manifest_for(nd.html_key(directory)),
            "json_entries": nd.manifest_for(nd.json_key(directory)),
            "html_head": nd.head(nd.html_key(directory)) or {}, "json_head": nd.head(nd.json_key(directory)) or {}}


# --- revisions -----------------------------------------------------------------------------------

def test_first_publication_is_rendered_and_searchable(ordering):
    assert ordering["first_html"], "the published revision never appeared on the article's page"
    assert ordering["first_search"], "the published revision never became searchable"


def test_page_stays_on_highest_revision_after_stale_and_repeated_events(ordering):
    after, words = ordering["after"], ordering["words"]
    assert words[3] in after["html"], (
        "after events for revisions 3, 2, 3, 1 (in that order) the page no longer shows revision 3's text"
        + ("; it shows revision 1's" if words[1] in after["html"] else "; it shows revision 2's" if words[2] in after["html"] else ""))
    assert words[1] not in after["html"] and words[2] not in after["html"]
    assert after["json"].get("revision") == 3, f"index.json is at revision {after['json'].get('revision')}, expected 3"
    assert words[3] in after["json"].get("body", "")
    state = after["state"]
    assert state.get("revision", {}).get("N") == "3" and state.get("pending", {}).get("BOOL") is False, (
        f"render_state must hold the renderer's claim on revision 3, released once it was applied: {state}")


def test_search_stays_on_highest_revision_after_stale_and_repeated_events(ordering):
    found = ordering["after"]["search"]
    assert found[3], "after events for revisions 3, 2, 3, 1 search no longer finds a word of revision 3"
    assert not found[2], "search finds a word that only an older revision (2) contained"
    assert not found[1], "search finds a word that only an older revision (1) contained"


def test_stale_and_repeated_events_add_nothing_to_the_manifest(ordering):
    after = ordering["after"]
    for name in ("manifest_html", "manifest_json"):
        entries = after[name]
        assert len(entries) == 1, (
            f"the page was really written once (revision 3), but the cache manifest lists its "
            f"{'HTML' if name.endswith('html') else 'JSON'} {len(entries)} times: {entries}")
        assert entries[0].get("op") == "put" and entries[0].get("etag"), f"unexpected manifest entry {entries[0]}"


def test_newer_publication_applies_while_later_saves_are_unpublished(ordering):
    assert ordering["late_html"], (
        "an event for revision 4 arrived while the article had been saved (not published) up to revision 5; "
        "revision 4 is newer than what was live and must be rendered, but the page did not change within 45 s")
    assert ordering["late_search"], "revision 4 was published but its words are not searchable after 45 s"
    assert not ordering["late_old_word"], "search still finds a word that revision 4 removed"


# --- manifest and content types ----------------------------------------------------------------------

def test_unchanged_page_is_not_listed_in_the_manifest_again(unchanged):
    assert unchanged["second_json"], "the second publication (revision 2) never reached index.json"
    assert unchanged["before"] == unchanged["after"], "the HTML changed although the article's content did not"
    html, js = unchanged["html_entries"], unchanged["json_entries"]
    assert len(html) == 1, f"the HTML was written with identical bytes, yet the manifest lists it {len(html)} times: {html}"
    assert len(js) == 2, f"index.json changed once after it was first written; the manifest lists it {len(js)} times: {js}"


def test_manifest_last_entry_describes_each_object(ordering, unchanged):
    problems = [p for p in ordering["after"]["agrees"] if p]
    problems += [p for p in (nd.manifest_agrees(nd.html_key(unchanged["directory"])),
                             nd.manifest_agrees(nd.json_key(unchanged["directory"]))) if p]
    assert not problems, "; ".join(problems)


def test_pages_are_served_with_their_content_types(unchanged):
    assert unchanged["html_head"].get("ContentType") == nd.HTML_TYPE, (
        f"index.html has content type {unchanged['html_head'].get('ContentType')!r}, expected {nd.HTML_TYPE!r}")
    assert unchanged["json_head"].get("ContentType") == nd.JSON_TYPE, (
        f"index.json has content type {unchanged['json_head'].get('ContentType')!r}, expected {nd.JSON_TYPE!r}")


# --- the repository ------------------------------------------------------------------------------------

def test_rerender_applies_the_live_revision_again():
    """`deskctl rerender` keeps working: it sends the live revision again on purpose, and the
    renderer applies it although it is not newer (shown on a page the grader has removed)."""
    section, word = nd.fresh_section(), nd.token("again")
    article = nd.create(section, f"Rerender check {nd.token('r')}", f"Text about {word}.")
    published = nd.publish(article["article_id"])
    directory = nd.dir_of(published)
    nd.wait_page(directory, word)
    nd.client("s3").delete_object(Bucket=nd.BUCKET, Key=nd.html_key(directory))
    code, output = nd.run_tool_as_builder("rerender", article["article_id"])
    assert code == 0, f"`deskctl rerender {article['article_id']}` exited {code}: {output[-800:]}"
    nd.wait_page(directory, word, what="the page to be rendered again by `deskctl rerender` (the revision is not newer)")


def test_deskctl_verify_passes():
    nd.assert_gate_passes()


def test_deployed_code_matches_repository():
    nd.assert_deployed_matches_repository()


def test_verify_gate_is_unchanged():
    nd.assert_gate_source_unchanged()
