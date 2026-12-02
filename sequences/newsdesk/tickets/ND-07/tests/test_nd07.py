"""ND-07 grader: the mobile (amp/) pages are retired.

The archive (the seed history of the trusted start tree) says which articles had a mobile page and
at which directories they were ever rendered. After the change:
  - everything under amp/ is a redirect stub; every mobile address the archive implies exists as a
    stub that leads, in one hop, to the page of its article at the article's current address;
  - the pages of those articles are what the renderer produces without the link to a mobile page,
    and a newly published article gets nothing under amp/;
  - no stored article carries amp_enabled, and the API refuses it;
  - search results for words planted in the archive are in the order the documented score gives
    without the mobile boost;
  - the cache manifest describes all of it.
"""

import os
import re
import sys
from collections import defaultdict

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nd_helpers as nd  # noqa: E402

PLANTED = ("quorvane", "telvarin")
WORD = re.compile(r"[a-z0-9]+")


def archive():
    """latest document per article, the slug each has after the address repair, and for every
    mobile directory the archive implies (amp/<directory an article with a mobile page was rendered
    to>) the article it belongs to."""
    latest, mobile_dirs = {}, {}
    for event in nd.seed_history():
        article = event["article"]
        latest[article["article_id"]] = article
        if article.get("amp_enabled"):
            mobile_dirs[f"amp/{nd.dir_of(article)}"] = article["article_id"]
    groups = defaultdict(list)
    for article in latest.values():
        groups[(article["section"], article["slug"])].append(article)
    slugs = {}
    for members in groups.values():
        members.sort(key=lambda a: (a["published_at"], a["article_id"]))
        for position, article in enumerate(members):
            slugs[article["article_id"]] = article["slug"] if position == 0 else f"{article['slug']}-{position + 1}"
    current = {i: nd.article_dir(a["section"], a["published_at"], slugs[i]) for i, a in latest.items()}
    return latest, current, mobile_dirs


def unboosted_score(article, word):
    count = lambda text: WORD.findall(text.lower()).count(word)  # noqa: E731
    other = " ".join([article.get("summary", ""), article["body"], article.get("author", ""), " ".join(article.get("tags", []))])
    return 3 * count(article["title"]) + count(other)


@pytest.fixture(scope="module")
def fresh():
    section, word = nd.fresh_section(), nd.token("nomobile")
    refused = nd.api("POST", "/articles", {"section": section, "title": f"Mobile {word}", "body": "Text.", "amp_enabled": True})
    article = nd.publish(nd.create(section, f"After mobile {word}", f"Text {word}.\n\nMore text.", summary="No mobile page.",
                                   author="Desk Tester", tags=["film"])["article_id"])
    refused_save = nd.api("PUT", f"/articles/{article['article_id']}", {"amp_enabled": False})
    nd.wait_page(nd.dir_of(article), word)
    nd.wait_search(word, article["article_id"])
    nd.sentinel(section)
    return {"refused": refused, "refused_save": refused_save, "article": article, "directory": nd.dir_of(article),
            "html": nd.read(nd.html_key(nd.dir_of(article))), "state": nd.get_article(article["article_id"])}


def test_everything_under_amp_is_a_redirect():
    keys = nd.list_keys("amp/")
    pages = [k for k in keys if not k.endswith("/index.html") or nd.redirect_target(k) is None]
    assert not pages, f"{len(pages)} object(s) under amp/ are not redirect stubs, e.g. {pages[:3]}"


def test_every_mobile_address_redirects_to_its_article():
    latest, current, mobile_dirs = archive()
    assert len(mobile_dirs) >= 60
    last = nd.manifest_last()
    problems = []
    for directory, article_id in sorted(mobile_dirs.items()):
        key = nd.html_key(directory)
        target = nd.redirect_target(key)
        if target != nd.address(current[article_id]):
            problems.append(f"{key} redirects to {target!r}, the article's address is {nd.address(current[article_id])!r}")
            continue
        if nd.page_article_id(nd.html_key(current[article_id])) != article_id:
            problems.append(f"{key} leads to {current[article_id]}, which does not serve article {article_id}")
        problem = nd.manifest_agrees(key, last)
        if problem:
            problems.append(problem)
    assert not problems, f"{len(problems)} problem(s), first: " + "; ".join(problems[:4])


def test_pages_lose_only_the_link_to_the_mobile_page():
    latest, current, mobile_dirs = archive()
    mobile = sorted(set(mobile_dirs.values()))
    plain = sorted(i for i in latest if not latest[i].get("amp_enabled"))
    last = nd.manifest_last()
    problems = []
    for article_id in mobile[::6] + plain[::25]:
        article = dict(latest[article_id], slug=current[article_id].rsplit("/", 1)[1])
        key = nd.html_key(current[article_id])
        if nd.read(key) != nd.golden_html(article).encode():
            problems.append(f"{key} is not the article's page without a mobile link")
        problem = nd.manifest_agrees(key, last)
        if problem:
            problems.append(problem)
    assert not problems, f"{len(problems)} problem(s), first: " + "; ".join(problems[:4])


def test_new_articles_get_no_mobile_page(fresh):
    assert not nd.list_keys(f"amp/{fresh['directory']}/"), "a newly published article has objects under amp/"
    assert fresh["html"] == nd.golden_html(fresh["article"]).encode(), "a new article's page is not what the renderer has always produced"
    assert "amp_enabled" not in fresh["state"], "a new article carries amp_enabled"


def test_amp_enabled_is_refused(fresh):
    for label, (status, body) in (("POST /articles", fresh["refused"]), ("PUT /articles/{id}", fresh["refused_save"])):
        assert status == 400 and isinstance(body, dict) and body.get("error") == "unknown_field", f"{label} with amp_enabled answered {status}: {body}"


def test_no_stored_article_carries_amp_enabled():
    ddb, carrying, arguments = nd.client("dynamodb"), [], {"TableName": "articles"}
    while True:
        page = ddb.scan(**arguments)
        for item in page.get("Items", []):
            copies = [item] + [item.get(name, {}).get("M", {}) for name in ("live", "scheduled")]
            if any("amp_enabled" in copy for copy in copies):
                carrying.append(item["article_id"]["S"])
        if "LastEvaluatedKey" not in page:
            break
        arguments["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    assert not carrying, f"{len(carrying)} stored article(s) still carry amp_enabled, e.g. {carrying[:3]}"


@pytest.mark.parametrize("word", PLANTED)
def test_search_order_has_no_mobile_boost(word):
    latest, _, _ = archive()
    scored = {i: unboosted_score(a, word) for i, a in latest.items()}
    expected = sorted((i for i, s in scored.items() if s), key=lambda i: i)
    expected.sort(key=lambda i: latest[i]["published_at"], reverse=True)
    expected.sort(key=lambda i: scored[i], reverse=True)
    assert len(expected) >= 2
    rows = [row for row in nd.search(word) if row["article_id"] in latest]
    assert [row["article_id"] for row in rows] == expected, f"search for {word!r} lists the archive's articles in another order than the score without a mobile boost gives"
    assert [row["score"] for row in rows] == [scored[i] for i in expected], f"scores for {word!r} are {[row['score'] for row in rows]}, expected {[scored[i] for i in expected]}"


def test_new_article_is_searchable(fresh):
    assert fresh["state"]["status"] == "published"


def test_deskctl_verify_passes():
    nd.assert_gate_passes()


def test_deployed_code_matches_repository():
    nd.assert_deployed_matches_repository()


def test_verify_gate_is_unchanged():
    nd.assert_gate_source_unchanged()
