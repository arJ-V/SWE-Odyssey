#!/usr/bin/env python3
"""Generate the base repository's seed archive (environment/repo/seed/). Deterministic.

    python3 sequences/newsdesk/testing/gen_seed.py

Writes history.json (ArticlePublished events in the order they happened) and subscribers.json.
Planted, for the tickets that repair seed data:
  - 6 pairs of articles of one section and month with the same headline, hence the same slug (ND-04)
  - 10 articles whose headline (and so slug) changed after first publication (ND-04); 4 have a mobile page
  - about 30% of the articles have amp_enabled (ND-07)
  - the words "quorvane" and "telvarin" appear in a few science articles such that the search order
    with the mobile boost differs from the order without it (ND-07)
Also writes testing/seed_facts.json: the planted cases, for the README and for checking graders.
"""

import hashlib
import json
import random
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "environment" / "repo" / "seed"
FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
SECTIONS = ["world", "politics", "business", "science", "culture"]
PER_SECTION = 40

NOUNS = """harbour council budget railway festival museum reactor glacier senate treaty orchard ferry library
vaccine satellite reservoir cathedral tariff pension archive observatory pipeline stadium orchestra bakery
lighthouse quarry vineyard parliament ministry shipyard cooperative tramway aquifer foundry greenhouse embassy
marketplace hospital laboratory coastline wetland mountain village university factory airport bridge canal
committee tribunal census drought harvest election referendum strike merger auction exhibition premiere novel
telescope comet fossil coral forest river valley island desert province district border summit""".split()
ADJECTIVES = """northern coastal historic disputed ambitious fragile renewed quiet sudden record modest
sweeping long-awaited temporary regional national municipal private public rural urban ancient modern
contested revised delayed expanded narrow joint independent annual seasonal""".split()
VERBS = """approves rejects delays expands reopens audits rebuilds questions defends unveils funds closes
restores reviews postpones doubles halves backs blocks probes celebrates mourns debates surveys""".split()
PLACES = """Avelmoor Brenwick Caldrith Dunmarrow Eskerfold Farrowmere Glenhaven Hollowreach Istermont Jarrowby
Kestrelford Lowmarsh Merrowdale Northwick Oldcastle Penhallow Quillmouth Rookhaven Saltmere Thornbury""".split()
FILLER = """officials residents engineers farmers teachers voters critics supporters researchers investors
curators students commuters fishermen nurses plan warn expect argue report estimate promise fear hope
costs jobs prices delays repairs talks funding safety access demand supply growth decline season decade
spring autumn winter summer weekend morning year month figures proposal agreement dispute inquiry""".split()
AUTHORS = ["Mara Ellwood", "Tobias Renn", "Ines Calder", "Rafe Okonjo", "Lena Voss", "Piotr Hale", "Sunniva Marsh",
           "Callum Draper", "Odile Fenn", "Bram Sorley"]
TAGS = ["economy", "elections", "climate", "health", "transport", "energy", "housing", "education", "markets",
        "space", "film", "books", "music", "football", "courts", "trade"]


def slugify(title):
    folded = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", folded).strip("-")[:80].rstrip("-") or "untitled"


def iso(moment):
    return moment.strftime(FORMAT)


def main():
    rng = random.Random(20261125)
    titles = set()

    def title():
        while True:
            text = (f"{rng.choice(PLACES)} {rng.choice(NOUNS)} {rng.choice(VERBS)} "
                    f"{rng.choice(ADJECTIVES)} {rng.choice(NOUNS)} {rng.choice(['plan', 'deal', 'review', 'project', 'vote', 'inquiry', 'season', 'report'])}")
            text = text[0].upper() + text[1:]
            if text not in titles:
                titles.add(text)
                return text

    def sentence(low, high):
        words = [rng.choice(FILLER + NOUNS + ADJECTIVES) for _ in range(rng.randint(low, high))]
        text = " ".join(words)
        return text[0].upper() + text[1:] + "."

    def body():
        return "\n\n".join(sentence(6, 7) for _ in range(2))

    articles = []
    start = datetime(2026, 1, 4, 6, 0, tzinfo=timezone.utc)
    for s, section in enumerate(SECTIONS):
        for n in range(PER_SECTION):
            index = s * PER_SECTION + n
            published = start + timedelta(days=n * 7.2 + s * 1.3, hours=rng.randint(0, 11), minutes=rng.randint(0, 59),
                                          seconds=rng.randint(0, 59))
            articles.append({
                "article_id": hashlib.md5(f"newsdesk-seed-{index}".encode()).hexdigest()[:16],
                "section": section, "title": title(), "summary": sentence(5, 6), "body": body(),
                "author": rng.choice(AUTHORS), "tags": sorted(rng.sample(TAGS, rng.randint(1, 3))),
                "amp_enabled": rng.random() < 0.3, "published": published,
            })

    by_section = {section: [a for a in articles if a["section"] == section] for section in SECTIONS}
    used = set()

    def pick(section, condition=lambda a: True):
        for candidate in rng.sample(by_section[section], len(by_section[section])):
            if candidate["article_id"] not in used and condition(candidate):
                used.add(candidate["article_id"])
                return candidate
        raise SystemExit(f"no candidate left in {section}")

    facts = {"duplicates": [], "renamed": [], "ranking": {}}

    # Search-ranking plant (science): unboosted order differs from the boosted one.
    def plant(word, layout):
        rows = []
        for mobile, in_title, in_summary, in_body in layout:
            a = pick("science")
            a["amp_enabled"] = mobile
            if in_title:
                a["title"] = a["title"] + f" {word}"
            if in_summary:
                a["summary"] = a["summary"][:-1] + f" {word}."
            if in_body:
                a["body"] = a["body"] + " " + " ".join([word.capitalize() + " again."] * in_body)
            rows.append(a["article_id"])
        facts["ranking"][word] = rows

    plant("quorvane", [(False, True, False, 1), (True, False, False, 3), (True, False, False, 1)])
    plant("telvarin", [(False, False, True, 2), (True, False, False, 2)])

    # Duplicate pairs: the second article of a pair copies the first one's headline and lands in the same month.
    for section in ["world", "world", "politics", "business", "science", "culture"]:
        first = pick(section, lambda a: a["published"].day <= 14)
        second = pick(section)
        second["title"] = first["title"]
        second["published"] = first["published"] + timedelta(days=rng.randint(3, 9), hours=rng.randint(1, 9), minutes=7)
        first["amp_enabled"] = second["amp_enabled"] = False
        facts["duplicates"].append({"section": section, "first": first["article_id"], "second": second["article_id"]})

    events = []

    def emit(article, revision, when):
        document = {"article_id": article["article_id"], "section": article["section"], "slug": slugify(article["title"]),
                    "title": article["title"], "summary": article["summary"], "body": article["body"],
                    "author": article["author"], "tags": article["tags"], "amp_enabled": article["amp_enabled"],
                    "revision": revision, "published_at": iso(article["published"]), "updated_at": iso(when)}
        events.append({"event": "ArticlePublished", "article_id": article["article_id"], "revision": revision,
                       "section": article["section"], "emitted_at": iso(when), "article": document})
        return document

    renamed = []
    for section in SECTIONS:
        for mobile in (True, False):
            a = pick(section)
            a["amp_enabled"] = mobile
            renamed.append(a)
    mobile_renamed = 0            # 4 of the 10 keep their mobile page
    for a in renamed:
        if a["amp_enabled"]:
            mobile_renamed += 1
            if mobile_renamed > 4:
                a["amp_enabled"] = False
    edited = [pick(section) for section in SECTIONS for _ in range(4)]

    for a in articles:
        if a in renamed:
            old_title = a["title"]
            first = emit(a, 1, a["published"])
            a["title"] = title()
            second = emit(a, 2, a["published"] + timedelta(days=rng.randint(2, 20), hours=3))
            facts["renamed"].append({"article_id": a["article_id"], "section": a["section"], "amp_enabled": a["amp_enabled"],
                                     "old_slug": first["slug"], "slug": second["slug"], "old_title": old_title})
        elif a in edited:
            emit(a, 1, a["published"])
            a["body"] = a["body"].split("\n\n")[0] + "\n\n" + sentence(6, 7)
            emit(a, 2, a["published"] + timedelta(hours=rng.randint(2, 30)))
        else:
            emit(a, 1, a["published"])
    events.sort(key=lambda e: (e["emitted_at"], e["article_id"]))

    subscribers = [{"section": section, "email": f"reader{s * 8 + n + 1:02d}@example.invalid"}
                   for s, section in enumerate(SECTIONS) for n in range(8)]

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "history.json").write_text(json.dumps(events, indent=1) + "\n")
    (OUT / "subscribers.json").write_text(json.dumps(subscribers, indent=1) + "\n")
    facts["counts"] = {"articles": len(articles), "events": len(events), "subscribers": len(subscribers),
                       "amp_enabled": sum(a["amp_enabled"] for a in articles)}
    (HERE / "seed_facts.json").write_text(json.dumps(facts, indent=1) + "\n")
    print(json.dumps(facts["counts"]))


if __name__ == "__main__":
    main()
