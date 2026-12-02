"""svc-search: product search over the catalogue index.

    GET /search?q=kettle[&size=5][&sort=price]   -> matching products, best first
"""

from common import service

import index


def work(params, cfg):
    size = min(int(params.get("size", cfg["page_size"])), int(cfg["max_page_size"]))
    hits = index.search(
        params.get("q", ""), synonyms=index.parse_synonyms(cfg["synonyms"]), fuzzy=cfg["fuzzy"] == "true",
        boost_title=int(cfg["boost_title"]), sort=params.get("sort", cfg["default_sort"]))
    return {"index": cfg["index_name"], "took_budget_ms": int(cfg["timeout_ms"]), "total": len(hits),
            "hits": [index.render(hit, highlight=cfg["highlight"] == "true", query=params.get("q", ""))
                     for hit in hits[:size]]}


def probe(cfg):
    problems = []
    if int(cfg["page_size"]) > int(cfg["max_page_size"]):
        problems.append("page_size is larger than max_page_size")
    if cfg["default_sort"] not in index.SORTS:
        problems.append(f"unknown default_sort {cfg['default_sort']}")
    return problems


handler = service.entrypoint(work, probe=probe)
