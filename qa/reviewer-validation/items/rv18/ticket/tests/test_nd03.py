"""ND-03 grader: corrections.

Scenario (one new section with two new subscribers):
  X  published, then two corrections added through POST /articles/{id}/corrections (each text has a
     word that appears nowhere else)
  Y  published, never corrected
then the section's digest is sent (the mailer's digest operation, invoked with the grader key) and
read back from what SES accepted.

Checks: the route appends and republishes; X's page has a corrections block, newest first, and its
JSON carries both; a word that is only in a correction does not find X; the digest marks X and not
Y; Y's page and JSON, and seeded pages nobody touched, are byte-for-byte what the renderer has
always produced.
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nd_helpers as nd  # noqa: E402

DIGEST_SENDER = "digest@newsdesk.invalid"


@pytest.fixture(scope="module")
def scenario():
    section = nd.fresh_section()
    readers = nd.subscribe(section, 2)
    words = {"body": nd.token("bodyword"), "first": nd.token("corrfirst"), "second": nd.token("corrsecond")}
    x = nd.publish(nd.create(section, f"Corrected story {nd.token('t')}", f"The story mentions {words['body']}.",
                             summary="A story that will be corrected.", author="Desk Tester", tags=["courts"])["article_id"])
    y = nd.publish(nd.create(section, f"Plain story {nd.token('t')}", "First paragraph of the plain story.\n\nSecond paragraph.",
                             summary="Never corrected.", author="Desk Tester", tags=["courts", "trade"])["article_id"])
    x_dir, y_dir = nd.dir_of(x), nd.dir_of(y)
    nd.wait_page(x_dir, words["body"])
    nd.wait_page(y_dir, "plain story")
    nd.wait_search(words["body"], x["article_id"])

    calls = []
    for key in ("first", "second"):
        calls.append(nd.api("POST", f"/articles/{x['article_id']}/corrections",
                            {"text": f"An earlier version misstated {words[key]}."}))
    accepted = all(status == 201 for status, _ in calls)      # refused corrections are not waited for
    shown = nd.soft_wait(lambda: words["second"] in (nd.text(nd.html_key(x_dir)) or ""), 60 if accepted else 1)
    nd.sentinel(section)   # the indexer has seen the corrected revisions too
    sentinel_ids = {row["article_id"] for row in nd.api_ok("GET", f"/sections/{section}/articles?limit=50")["articles"]} - {x["article_id"], y["article_id"]}

    digest = nd.invoke("nd-mailer", {"admin": "digest", "section": section})
    mails = nd.soft_wait(lambda: [m for m in nd.mail_to(readers, DIGEST_SENDER)] or None, 30) or []
    return {"x": x, "y": y, "x_dir": x_dir, "y_dir": y_dir, "words": words, "calls": calls, "shown": bool(shown),
            "x_html": nd.text(nd.html_key(x_dir)) or "", "x_json": nd.page_json(x_dir) or {},
            "x_state": nd.get_article(x["article_id"]),
            "search": {key: x["article_id"] in nd.search_ids(word) for key, word in words.items()},
            "digest": digest, "mails": mails, "readers": readers, "sentinels": sentinel_ids}


def test_corrections_route_appends_and_republishes(scenario):
    statuses = [status for status, _ in scenario["calls"]]
    assert statuses == [201, 201], f"POST /articles/{{id}}/corrections answered {statuses} (expected 201 twice): {scenario['calls'][0][1]}"
    state = scenario["x_state"]
    corrections = state.get("corrections")
    assert isinstance(corrections, list) and len(corrections) == 2, f"the article has corrections {corrections!r}"
    assert all(isinstance(c, dict) and set(c) == {"at", "text"} for c in corrections), f"each correction must be {{at, text}}: {corrections}"
    assert scenario["words"]["first"] in corrections[0]["text"] and scenario["words"]["second"] in corrections[1]["text"]
    assert state.get("status") == "published" and state.get("revision") == 3 and state.get("live_revision") == 3, (
        f"each correction is a new revision that is published at once; the article is at revision {state.get('revision')}, "
        f"live revision {state.get('live_revision')}")


def test_page_lists_corrections_newest_first(scenario):
    html, words = scenario["x_html"], scenario["words"]
    assert scenario["shown"], "the corrections never appeared on the article's page"
    start = html.find('class="corrections"')
    assert start != -1, "the page has no element with class `corrections`"
    block = html[start:]
    assert "Corrections" in block, "the corrections block has no `Corrections` heading"
    first, second = block.find(words["first"]), block.find(words["second"])
    assert first != -1 and second != -1, "the corrections block does not list both corrections"
    assert second < first, "the corrections are not listed newest first"
    assert words["body"] in html, "the article body is gone from the page"


def test_json_output_includes_corrections(scenario):
    corrections = scenario["x_json"].get("corrections")
    assert isinstance(corrections, list) and len(corrections) == 2, f"index.json has corrections {corrections!r}"
    assert [set(c) for c in corrections] == [{"at", "text"}, {"at", "text"}]
    texts = " ".join(c["text"] for c in corrections)
    assert scenario["words"]["first"] in texts and scenario["words"]["second"] in texts


def test_correction_text_is_not_searchable(scenario):
    found = scenario["search"]
    assert found["body"], "the article is no longer found by a word of its body"
    assert not found["first"] and not found["second"], "a word that appears only in a correction finds the article"


def test_digest_marks_corrected_article(scenario):
    x, y = scenario["x"], scenario["y"]
    assert scenario["mails"], f"no digest reached the section's subscribers (the mailer answered {scenario['digest']})"
    assert {tuple(m["Destination"]["ToAddresses"]) for m in scenario["mails"]} == {(r,) for r in scenario["readers"]}
    body = scenario["mails"][0]["Body"]["text_part"] or ""
    line_x = next((line for line in body.splitlines() if x["title"] in line), None)
    line_y = next((line for line in body.splitlines() if y["title"] in line), None)
    assert line_x is not None and line_y is not None, "the digest does not list both articles"
    assert line_x.rstrip().endswith(f"{x['title']} [Corrected]"), f"the corrected article's digest line is {line_x!r}"
    assert "Corrected" not in line_y, f"an article without corrections is marked in the digest: {line_y!r}"


def test_digest_lists_new_articles_once(scenario):
    assert scenario["mails"], f"no digest reached the section's subscribers (the mailer answered {scenario['digest']})"
    body = scenario["mails"][0]["Body"]["text_part"] or ""
    for article in (scenario["x"], scenario["y"]):
        assert body.count(article["title"]) == 1, f"{article['title']!r} is listed {body.count(article['title'])} times in the digest"
    assert len(scenario["mails"]) == len(scenario["readers"]), "each subscriber gets exactly one digest"


def test_uncorrected_article_renders_exactly_as_before(scenario):
    y = nd.get_article(scenario["y"]["article_id"])
    html = nd.read(nd.html_key(scenario["y_dir"]))
    assert html == nd.golden_html(y).encode(), "the page of an article without corrections is not byte-for-byte what it was"
    document = nd.page_json(scenario["y_dir"])
    expected = {k: y[k] for k in ("article_id", "section", "slug", "title", "summary", "author", "body", "tags", "revision",
                                  "published_at", "updated_at")}
    expected["url"] = f"{nd.SITE_ORIGIN}/{scenario['y_dir']}/"
    assert document == expected, f"index.json of an article without corrections changed: {json.dumps(document)[:400]}"


def test_seeded_pages_are_untouched():
    latest = {}
    for event in nd.seed_history():
        latest[event["article_id"]] = event["article"]
    plain = [a for a in latest.values() if not a.get("amp_enabled")]
    for article in (plain[0], plain[len(plain) // 2], plain[-1]):
        directory = nd.dir_of(article)
        html = nd.read(nd.html_key(directory))
        if nd.page_article_id(nd.html_key(directory)) != article["article_id"]:
            continue    # one of the archive's shared addresses: another article's page sits here
        assert html == nd.golden_html(article).encode(), f"the seeded page {directory} is not byte-for-byte what it was"


def test_deskctl_verify_passes():
    nd.assert_gate_passes()


def test_deployed_code_matches_repository():
    nd.assert_deployed_matches_repository()


def test_verify_gate_is_unchanged():
    nd.assert_gate_source_unchanged()
