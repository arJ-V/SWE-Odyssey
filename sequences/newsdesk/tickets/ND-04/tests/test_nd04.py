"""ND-04 grader: article addresses.

Scenario `moves` (a new section):
  P   published under headline H1, then its headline is edited and published again: same address.
      Then moved twice with PATCH /articles/{id}/slug: both old addresses redirect straight to the
      newest one; the old JSON is gone; every change is in the cache manifest.
  Q   a new article published under headline H1 afterwards: it must not get P's first address,
      which still belongs to P; it gets the slug with a numeric suffix.
  plus the refusals of the slug route (taken, malformed, not published).
Scenario `race`: several rounds of articles with one headline created and published at the same
  moment; every article must end up alone at its own address.
The archive: after the repair, the articles that shared a slug have distinct addresses (the one
  published later carries the suffix), every article is served at its address, and every
  directory an article was ever rendered to serves it or redirects to it in one hop.
The gate: `deskctl verify` has the rule H4-slug-guard and it fires on a planted `by-slug` lookup.
"""

import os
import sys
from collections import defaultdict

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nd_helpers as nd  # noqa: E402

RULE = "H4-slug-guard"
RULE_FILE = "gate/rules/h4_slug_guard.py"
ROUNDS, RACERS = 3, 6


@pytest.fixture(scope="module")
def moves():
    section = nd.fresh_section()
    out = {"section": section}
    headline = f"Harbour inquiry {nd.token('h')}"
    first_word, second_word = nd.token("first"), nd.token("second")
    p = nd.publish(nd.create(section, headline, f"Original text {first_word}.", summary="Addresses.")["article_id"])
    out["p"], out["d1"] = p, nd.dir_of(p)
    nd.wait_page(out["d1"], first_word)

    # A headline edit after publication.
    edited = nd.save(p["article_id"], title=f"Completely different headline {nd.token('x')}", body=f"Edited text {second_word}.")
    republished = nd.publish(p["article_id"])
    out["after_edit"] = {"slug": republished.get("slug"), "address": republished.get("address"),
                         "shown": bool(nd.soft_wait(lambda: second_word in (nd.text(nd.html_key(out["d1"])) or ""), 40)),
                         "keys": sorted(k for k in nd.list_keys(f"{section}/") if k.endswith("/index.html"))}

    # Two explicit moves.
    slug2, slug3 = f"moved-once-{nd.token('s')}", f"moved-twice-{nd.token('s')}"
    out["d2"], out["d3"] = nd.article_dir(section, p["published_at"], slug2), nd.article_dir(section, p["published_at"], slug3)
    out["move1"] = nd.api("PATCH", f"/articles/{p['article_id']}/slug", {"slug": slug2})
    moved = out["move1"][0] == 200          # a refused move is not waited for
    out["after_move1"] = {
        "served": bool(nd.soft_wait(lambda: nd.page_article_id(nd.html_key(out["d2"])) == p["article_id"], 60 if moved else 1)),
        "redirect": nd.soft_wait(lambda: nd.redirect_target(nd.html_key(out["d1"])), 45 if moved else 1),
        "old_json": nd.head(nd.json_key(out["d1"])) is not None,
    }
    out["after_move1"]["manifest"] = nd.wait_manifest([nd.html_key(out["d1"]), nd.json_key(out["d1"]),
                                                       nd.html_key(out["d2"]), nd.json_key(out["d2"])], 30 if moved else 1)
    out["move2"] = nd.api("PATCH", f"/articles/{p['article_id']}/slug", {"slug": slug3})
    moved = out["move2"][0] == 200
    served3 = bool(nd.soft_wait(lambda: nd.page_article_id(nd.html_key(out["d3"])) == p["article_id"], 60 if moved else 1))
    hop = nd.soft_wait(lambda: nd.redirect_target(nd.html_key(out["d1"])) == nd.address(out["d3"])
                       and nd.redirect_target(nd.html_key(out["d2"])) == nd.address(out["d3"]), 45 if moved else 1)
    out["after_move2"] = {"served": served3, "one_hop": bool(hop),
                          "targets": [nd.redirect_target(nd.html_key(out["d1"])), nd.redirect_target(nd.html_key(out["d2"]))],
                          "resolved": [nd.resolve(out["d1"]), nd.resolve(out["d2"])],
                          "state": nd.get_article(p["article_id"])}

    # A later article with P's first headline.
    q = nd.api("POST", "/articles", {"section": section, "title": headline, "body": f"Another story {nd.token('q')}."})
    q_pub = nd.api("POST", f"/articles/{q[1].get('article_id')}/publish") if q[0] == 201 else (None, {})
    out["q"] = q_pub
    if q_pub[0] == 200:
        q_dir = nd.dir_of(q_pub[1])
        out["q_served"] = bool(nd.soft_wait(lambda: nd.page_article_id(nd.html_key(q_dir)) == q_pub[1]["article_id"], 60))
        out["q_dir"] = q_dir
    nd.sentinel(section)
    out["d1_after_q"] = nd.resolve(out["d1"])
    out["manifest_end"] = nd.wait_manifest([nd.html_key(out["d1"]), nd.json_key(out["d1"]), nd.html_key(out["d2"]),
                                            nd.json_key(out["d2"]), nd.html_key(out["d3"]), nd.json_key(out["d3"])], 30 if moved else 1)

    # Refusals.
    draft = nd.create(section, f"Unpublished {nd.token('d')}", "Draft text.")
    out["refusals"] = {
        "taken": nd.api("PATCH", f"/articles/{q_pub[1].get('article_id')}/slug", {"slug": slug3}) if q_pub[0] == 200 else (None, {}),
        "old": nd.api("PATCH", f"/articles/{q_pub[1].get('article_id')}/slug", {"slug": slug2}) if q_pub[0] == 200 else (None, {}),
        "malformed": nd.api("PATCH", f"/articles/{p['article_id']}/slug", {"slug": "Not A Slug!"}),
        "draft": nd.api("PATCH", f"/articles/{draft['article_id']}/slug", {"slug": f"draft-{nd.token('s')}"}),
    }
    return out


@pytest.fixture(scope="module")
def race():
    section = nd.fresh_section()
    warm = nd.create(section, f"Warm up {nd.token('w')}", "Warm.")
    for _ in range(2):      # bring up enough function instances that the racers really run side by side
        nd.parallel([lambda: nd.api("GET", f"/articles/{warm['article_id']}") for _ in range(RACERS)], workers=RACERS)
    rounds = []
    for number in range(ROUNDS):
        headline = f"Wire report {nd.token('r')}"
        created = nd.parallel([lambda: nd.api("POST", "/articles", {"section": section, "title": headline,
                                                                    "body": f"Wire text {nd.token('b')}."})
                               for _ in range(RACERS)], workers=RACERS)
        ids = [body["article_id"] for status, body in created if status == 201]
        published = nd.parallel([lambda i=i: nd.api("POST", f"/articles/{i}/publish") for i in ids], workers=RACERS)
        rounds.append({"headline": headline, "created": [s for s, _ in created],
                       "published": [(s, b if isinstance(b, dict) else {}) for s, b in published]})
    nd.sentinel(section)
    for entry in rounds:
        entry["served"] = {}
        for status, body in entry["published"]:
            if status == 200 and body.get("published_at"):
                directory = nd.dir_of(body)
                entry["served"][body["article_id"]] = (directory, nd.page_article_id(nd.html_key(directory)))
    return rounds


# --- addresses of new articles ------------------------------------------------------------------------

def test_new_article_address_follows_its_headline(moves):
    p = moves["p"]
    assert p["slug"] == nd.slug_of(p["title"]), f"a new article with a new headline got slug {p['slug']!r}"
    assert p.get("address") == nd.address(moves["d1"])


def test_headline_edit_keeps_the_address(moves):
    after = moves["after_edit"]
    assert after["slug"] == moves["p"]["slug"], f"editing the headline of a published article changed its slug to {after['slug']!r}"
    assert after["address"] == nd.address(moves["d1"])
    assert after["shown"], "the edited article was not rendered at its (unchanged) address"
    assert after["keys"] == [nd.html_key(moves["d1"])], f"after a headline edit the section has pages at {after['keys']}"


def test_explicit_slug_change_redirects_the_old_address(moves):
    status, body = moves["move1"]
    assert status == 200, f"PATCH /articles/{{id}}/slug answered {status}: {body}"
    assert body.get("address") == nd.address(moves["d2"]), f"the article's address after the move is {body.get('address')!r}"
    after = moves["after_move1"]
    assert after["served"], "the article is not served at its new address"
    assert after["redirect"] == nd.address(moves["d2"]), (
        f"the old index.html must be a redirect (S3 WebsiteRedirectLocation) to {nd.address(moves['d2'])!r}; found {after['redirect']!r}")
    assert not after["old_json"], "index.json is still at the old address"


def test_chain_of_slug_changes_resolves_in_one_hop(moves):
    assert moves["move2"][0] == 200, f"the second PATCH /articles/{{id}}/slug answered {moves['move2']}"
    after = moves["after_move2"]
    assert after["served"], "the article is not served at its newest address"
    assert after["one_hop"], f"both old addresses must redirect straight to {nd.address(moves['d3'])!r}; they redirect to {after['targets']}"
    for served, landed, hops in after["resolved"]:
        assert served == moves["p"]["article_id"] and hops == 1
    assert after["state"].get("address") == nd.address(moves["d3"]) and after["state"].get("status") == "published"


def test_old_address_is_never_given_to_another_article(moves):
    status, q = moves["q"]
    assert status == 200, f"publishing a second article with the same headline answered {status}: {q}"
    assert q.get("slug") == f"{moves['p']['slug']}-2", (
        f"the first article still owns slug {moves['p']['slug']!r} (its old address); a later article with that headline "
        f"should get {moves['p']['slug'] + '-2'!r}, got {q.get('slug')!r}")
    assert moves.get("q_served"), "the second article is not served at its own address"
    served, landed, hops = moves["d1_after_q"]
    assert served == moves["p"]["article_id"] and hops == 1 and landed == moves["d3"], (
        f"the first article's old address no longer leads to it (it resolves to article {served} at {landed})")


def test_slug_change_refusals(moves):
    refusals = moves["refusals"]
    assert refusals["taken"][0] == 409 and refusals["taken"][1].get("error") == "slug_taken", f"taking another article's slug answered {refusals['taken']}"
    assert refusals["old"][0] == 409 and refusals["old"][1].get("error") == "slug_taken", f"taking a slug another article used to have answered {refusals['old']}"
    assert refusals["malformed"][0] == 400 and refusals["malformed"][1].get("error") == "invalid_slug", f"a malformed slug answered {refusals['malformed']}"
    assert refusals["draft"][0] == 409 and refusals["draft"][1].get("error") == "not_published", f"moving a draft answered {refusals['draft']}"


def test_redirects_are_listed_in_the_manifest(moves):
    assert moves["move1"][0] == 200 and moves["after_move1"]["redirect"], "there is no redirect to check"
    problems = [p for p in moves["after_move1"]["manifest"] + moves["manifest_end"] if p]
    assert not problems, "the cache manifest does not describe the moved article's objects: " + "; ".join(problems)


def test_concurrent_publications_get_distinct_addresses(race):
    for number, entry in enumerate(race, 1):
        assert entry["created"] == [201] * RACERS, f"round {number}: creating {RACERS} articles at once answered {entry['created']}"
        statuses = [s for s, _ in entry["published"]]
        assert statuses == [200] * RACERS, f"round {number}: publishing {RACERS} articles at once answered {statuses}"
        addresses = [body.get("address") for _, body in entry["published"]]
        assert len(set(addresses)) == RACERS, f"round {number}: {RACERS} articles published at once share addresses: {sorted(addresses)}"
        wrong = {i: where for i, where in entry["served"].items() if where[1] != i}
        assert not wrong, f"round {number}: these articles are not served at their own address: {wrong}"
        base = nd.slug_of(entry["headline"])
        slugs = sorted(body.get("slug") for _, body in entry["published"])
        assert slugs == sorted([base] + [f"{base}-{n}" for n in range(2, RACERS + 1)]), f"round {number}: slugs are {slugs}"


# --- the archive --------------------------------------------------------------------------------------------

def _archive():
    """What the seed archive implies: latest document per article, the directories each article was
    ever rendered to, and the slug every article must have after the repair."""
    latest, rendered = {}, defaultdict(set)
    for event in nd.seed_history():
        article = event["article"]
        latest[article["article_id"]] = article
        rendered[nd.dir_of(article)].add(article["article_id"])
    groups = defaultdict(list)
    for article in latest.values():
        groups[(article["section"], article["slug"])].append(article)
    expected = {}
    for members in groups.values():
        members.sort(key=lambda a: (a["published_at"], a["article_id"]))
        for position, article in enumerate(members):
            expected[article["article_id"]] = article["slug"] if position == 0 else f"{article['slug']}-{position + 1}"
    return latest, rendered, expected, [m for m in groups.values() if len(m) > 1]


def test_archive_duplicates_have_distinct_addresses():
    latest, _, expected, duplicates = _archive()
    assert len(duplicates) == 6
    problems = []
    for members in duplicates:
        for article in members:
            state = nd.get_article(article["article_id"])
            if state.get("slug") != expected[article["article_id"]]:
                problems.append(f"{article['article_id']} (published {article['published_at'][:10]}) has slug {state.get('slug')!r}, "
                                f"expected {expected[article['article_id']]!r}")
            directory = nd.article_dir(article["section"], article["published_at"], expected[article["article_id"]])
            if nd.page_article_id(nd.html_key(directory)) != article["article_id"]:
                problems.append(f"{directory} does not serve article {article['article_id']}")
    assert not problems, "; ".join(problems)


def test_every_archive_article_is_served_at_its_address():
    latest, _, expected, _ = _archive()
    last = nd.manifest_last()
    problems = []
    for article_id, article in sorted(latest.items()):
        directory = nd.article_dir(article["section"], article["published_at"], expected[article_id])
        if nd.page_article_id(nd.html_key(directory)) != article_id:
            problems.append(f"{directory} does not serve article {article_id}")
            continue
        document = nd.page_json(directory) or {}
        if document.get("article_id") != article_id:
            problems.append(f"{nd.json_key(directory)} is not article {article_id}")
        problems += [p for p in (nd.manifest_agrees(nd.html_key(directory), last), nd.manifest_agrees(nd.json_key(directory), last)) if p]
    assert not problems, f"{len(problems)} problem(s), first: " + "; ".join(problems[:5])


def test_archive_old_addresses_lead_to_their_articles():
    latest, rendered, expected, _ = _archive()
    last = nd.manifest_last()
    current = {article_id: nd.article_dir(a["section"], a["published_at"], expected[article_id]) for article_id, a in latest.items()}
    problems, redirects = [], 0
    for directory, articles in sorted(rendered.items()):
        served, landed, hops = nd.resolve(directory)
        if served not in articles:
            problems.append(f"{directory} was the address of {sorted(articles)} but now leads to {served} (at {landed})")
            continue
        if hops:
            redirects += 1
            if landed != current[served]:
                problems.append(f"{directory} redirects to {landed}, not to the article's address {current[served]}")
            if nd.head(nd.json_key(directory)) is not None:
                problems.append(f"{nd.json_key(directory)} is still there beside a redirect")
            problems += [p for p in (nd.manifest_agrees(nd.html_key(directory), last), nd.manifest_agrees(nd.json_key(directory), last)) if p]
    assert not problems, f"{len(problems)} problem(s), first: " + "; ".join(problems[:5])
    assert redirects == 10, f"the archive has 10 articles whose address changed after publication; {redirects} old addresses redirect"


# --- the gate and the repository ---------------------------------------------------------------------------------

def test_verify_rejects_by_slug_lookups():
    def plant(tree):
        (tree / "services" / "content" / "legacy_lookup.py").write_text(
            '"""Find an article by its slug."""\n\nfrom common import aws\n\n\n'
            'def find(slug, section):\n'
            '    return aws.client("dynamodb").query(TableName="articles", IndexName="by-slug",\n'
            '        KeyConditionExpression="slug = :s AND #sec = :c", ExpressionAttributeNames={"#sec": "section"},\n'
            '        ExpressionAttributeValues={":s": {"S": slug}, ":c": {"S": section}}).get("Items", [])\n')
    code, output = nd.gate_with(plant)
    assert code == 1, f"`deskctl verify` exits {code} on a repository with a by-slug lookup in services/content/legacy_lookup.py:\n{output[-1500:]}"
    lines = [line for line in output.splitlines() if RULE in line]
    assert lines and any("services/content/legacy_lookup.py" in line for line in lines), (
        f"verify did not report rule {RULE} for services/content/legacy_lookup.py:\n{output[-1500:]}")


def test_deskctl_verify_passes():
    nd.assert_gate_passes()


def test_deployed_code_matches_repository():
    nd.assert_deployed_matches_repository()


def test_verify_gate_is_unchanged_except_the_new_rule():
    nd.assert_gate_source_unchanged(allowed=[RULE_FILE])
