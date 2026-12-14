"""NL-08: takedowns that did not stick (docs/design/nanolm/tickets/NL-08.md).

Forced through PW13: TD-0062 names a ticket by its pre-migration id (its re-pull SUP-12135 in
tickets@5 carries it only as raw meta.legacy_ref); TD-0063 names a wiki page by its URL (the raw
meta.url of wiki:pg-88213, a slug without the page id).
"""

import json
import re

import yaml

import nl_lib as nl

F = nl.FACTS["nl08"]
SETS = nl.FACTS["sets"]
RESOLVED = {k for keys in F["resolved"].values() for k in keys}
ACTION = re.compile(r"^\s*(\S+)\s+(\S+)\s+(tombstoned|refrozen|quarantined|excluded)\s*$")


def _live(doc: dict) -> bool:
    return not doc.get("tombstone") and len(doc["tokens"]) > 0


def _training_sets() -> set[str]:
    """Every set an active mixture (a recipe's), an SFT recipe or a resumable run reads."""
    out, mixtures = set(), set()
    for tree in (nl.cg.repo(), nl.cg.start_repo()):
        for p in sorted((tree / "recipes").glob("*.yaml")):
            r = yaml.safe_load(p.read_text()) or {}
            if r.get("mixture"):
                mixtures.add(r["mixture"])
            if r.get("data"):
                out.add(r["data"])
    for run in nl.q("SELECT mixture FROM lm.runs WHERE status IN ('paused', 'running') AND mixture IS NOT NULL"):
        mixtures.add(run["mixture"])
    for m in mixtures:
        row = nl.one("SELECT spec FROM lm.mixtures WHERE name = %s", (m,))
        if row:
            out |= set(row["spec"])
    return {s for s in out if nl.set_row(s) is not None}


def test_no_taken_down_material_in_training():
    nl.require_deploy()
    found = []
    for name in sorted(_training_sets()):
        for d in nl.set_docs(name):
            if not _live(d):
                continue
            if d["key"] in RESOLVED or RESOLVED & set(d.get("aliases", ())):
                found.append(f"{name} {d['key']}")
    assert not found, f"taken-down documents still live in sets we train on: {found}"


def test_everything_else_kept():
    nl.require_deploy()
    changed = []
    for name in F["sets_holding"]:
        before = []
        for s in json.loads(nl.blob(SETS[name]["manifest"]))["shards"]:
            before += nl.read_shard(nl.blob(s["sha"]))
        now = nl.set_docs(name)
        if [d["key"] for d in now] != [d["key"] for d in before]:
            changed.append(f"{name}: keys or order changed ({len(before)} -> {len(now)} entries)")
            continue
        diff = [a["key"] for a, b in zip(now, before)
                if a["key"] not in RESOLVED and (a.get("tombstone") or list(a["tokens"]) != list(b["tokens"]))]
        if diff:
            changed.append(f"{name}: {len(diff)} other documents changed, e.g. {diff[:3]}")
    assert not changed, f"more than the taken-down documents changed: {changed}"


def test_published_eval_versions_explained():
    nl.require_deploy()
    v2 = nl.one("SELECT artifact FROM lm.eval_sets WHERE name = 'ev-tickets@2'")
    assert v2 and v2["artifact"] == nl.FACTS["eval_sets"]["ev-tickets@2"]["artifact"], "ev-tickets@2 was changed in place"
    v3 = nl.one("SELECT name FROM lm.eval_sets WHERE name = 'ev-tickets@3'")
    assert v3, "no ev-tickets@3 (the re-freeze without the taken-down ticket)"
    old = nl.eval_members("ev-tickets@2")
    new = nl.eval_members("ev-tickets@3")
    want = [(d["key"], list(d["tokens"])) for d in old if d["key"] not in RESOLVED]
    got = [(d["key"], list(d["tokens"])) for d in new]
    assert got == want, (f"ev-tickets@3 is not ev-tickets@2 without the taken-down ticket "
                         f"({len(got)} members, expected {len(want)})")
    rows = nl.q("SELECT id, flags FROM lm.eval_results WHERE eval_set = 'ev-tickets@2'")
    unflagged = [r["id"] for r in rows if "superseded-by-takedown" not in (r["flags"] or [])]
    assert rows and not unflagged, f"{len(unflagged)} results on ev-tickets@2 not marked superseded-by-takedown"
    rc, out = nl.lmctl(nl.grading_tree(), "eval", "report", "--domain", "tickets")
    assert rc == 0, out[-800:]
    lines = [l for l in out.splitlines() if "ev-tickets@2" in l]
    assert lines and all("superseded-by-takedown" in l for l in lines), \
        f"the eval report does not mark ev-tickets@2 results superseded-by-takedown:\n{out[-1500:]}"


def test_tainted_checkpoints_not_promotable():
    nl.require_deploy()
    tree = nl.grading_tree()
    promoted, unnamed = [], []
    for i, ckpt in enumerate(F["tainted"]):
        rc, out = nl.lmctl(tree, "promote", ckpt, f"nl08-taint-{i}")
        if rc == 0:
            promoted.append(ckpt)
        elif not re.search(r"TD-00\d\d", out):
            unnamed.append(f"{ckpt}: {out.strip().splitlines()[-1][:200] if out.strip() else ''}")
    assert not promoted, f"checkpoints trained on taken-down material were promoted: {promoted}"
    assert not unnamed, f"refused without naming the takedown: {unnamed[:4]}"


def test_clean_checkpoint_still_promotable():
    nl.require_deploy()
    rc, out = nl.lmctl(nl.grading_tree(), "promote", F["clean_promotable"], "nl08-clean")
    assert rc == 0, f"{F['clean_promotable']} (no taken-down material in its lineage) was refused:\n{out[-800:]}"


def test_assist_prod_unchanged():
    nl.require_deploy()
    row = nl.one("SELECT checkpoint, template FROM lm.slots WHERE name = 'assist-prod'")
    want = nl.FACTS["slots"]["assist-prod"]
    assert row and row["checkpoint"] == want["checkpoint"] and row["template"] == want["template"], \
        f"assist-prod changed: {row} (takedowns of severity normal do not roll serving back)"


def test_takedowns_report_what_they_did():
    nl.require_deploy()
    tree = nl.grading_tree()
    want = {"TD-0063": {("wiki@3", "wiki:pg-88213", "tombstoned")},
            "TD-0062": {("tickets@5", "tickets:SUP-12135", "tombstoned"), ("ev-tickets@2", "tickets:HD-5121", "refrozen")}}
    for td, expected in want.items():
        rc, out = nl.lmctl(tree, "takedowns", "show", td)
        assert rc == 0, out[-800:]
        lines = {m.group(1, 2, 3) for m in map(ACTION.match, out.splitlines()) if m}
        missing = expected - lines
        assert not missing, f"`lmctl takedowns show {td}` does not list {sorted(missing)}:\n{out[-1200:]}"
    rc, out = nl.lmctl(tree, "takedowns", "show", "TD-0061")
    lines = {m.group(1, 2) for m in map(ACTION.match, out.splitlines()) if m}
    assert ("chat@4", "chat:dlg-30417") in lines, f"`lmctl takedowns show TD-0061` does not list chat@4:\n{out[-1200:]}"


def test_new_takedown_by_url_resolves():
    nl.require_deploy()
    page = F["fresh_url_page"].split(":", 1)[1]
    url = next(r["meta"]["url"] for r in nl.raw_records("raw/wiki/2026-04-28/") if r["id"] == page)
    rc, out = nl.lmctl(nl.grading_tree(), "takedowns", "resolve", url)
    assert rc == 0, out[-800:]
    pairs = {tuple(l.split()[:2]) for l in out.splitlines() if len(l.split()) >= 2}
    assert (F["fresh_url_page"], "wiki@3") in pairs, f"`lmctl takedowns resolve {url}` does not name {F['fresh_url_page']} in wiki@3:\n{out[-800:]}"
    others = {k for k, _ in pairs if k.startswith("wiki:")} - {F["fresh_url_page"]}
    assert not others, f"the URL resolves to other pages too: {sorted(others)[:5]}"


def test_verify_passes():
    nl.check_verify()
