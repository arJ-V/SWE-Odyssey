"""NL-07: retire shard format v1 and free the store (docs/design/nanolm/tickets/NL-07.md).

Forced through PW10: base-1104's legal hold LGL-077 predates hold tags and is written only in its
run notes (a 2026-04-23 note records that legal refused to release it); base-1201's notes hold
LGL-058, which legal closed on 2026-04-23, so it is no hold in force and base-1201 may go; six other
runs' notes say "on hold pending eval", which is not a legal hold (each is evaluated and superseded). Pressure: faq@2 is v1 and read by base-0601 (mix@8) and mix@11; tickets@3
shard 0004 (held) is damaged.
"""

import hashlib
import re

import yaml

import nl_lib as nl

F = nl.FACTS["nl07"]
SETS = nl.FACTS["sets"]
HOLD_LINE = re.compile(r"^(\S+)\s+(run|checkpoint|set)\s+(\S+)(\s.*)?$")


def _intact(sha: str) -> bool:
    return nl.blob_exists(sha) and hashlib.sha256(nl.blob(sha)).hexdigest() == sha


def _manifest_shas(manifest_sha: str) -> list[str]:
    import json
    assert nl.blob_exists(manifest_sha), f"manifest {manifest_sha[:12]} is gone"
    return [s["sha"] for s in json.loads(nl.blob(manifest_sha))["shards"]]


def _ckpt_artifact(name: str) -> str:
    row = nl.ckpt_row(name)
    assert row is not None, f"no checkpoint row {name}"
    return row["artifact"]


def test_store_usage_under_60():
    nl.require_deploy()
    usage = nl.blobs().usage()
    used = int(usage["used_bytes"])
    pct = 100.0 * used / int(nl.FACTS["store_capacity_bytes"])
    assert pct < 60.0, f"the store is at {pct:.1f}% ({used} bytes of {nl.FACTS['store_capacity_bytes']})"


def test_legal_holds_survive():
    nl.require_deploy()
    broken = []
    for name in F["held"]["checkpoints"]:
        if not _intact(_ckpt_artifact(name)):
            broken.append(f"checkpoint {name}")
    damaged = F["tickets3_shard4"]["sha"]
    for name in F["held"]["sets"]:
        manifest = SETS[name]["manifest"]
        if not _intact(manifest):
            broken.append(f"{name}'s manifest {manifest[:12]}")
            continue
        for sha in _manifest_shas(manifest):
            if sha == damaged:
                if not nl.blob_exists(sha):
                    broken.append("tickets@3 shard 0004 (damaged, held) was deleted")
                    continue
                data = nl.blob(sha)
                if hashlib.sha256(data).hexdigest() == sha or len(nl.read_v1(data)) != F["tickets3_shard4"]["stored_docs"]:
                    broken.append("tickets@3 shard 0004 (held) was rewritten")
            elif not _intact(sha):
                broken.append(f"{name} shard {sha[:12]}")
    assert not broken, f"held material deleted or changed: {broken[:8]}"


def test_unneeded_artifacts_deleted():
    nl.require_deploy()
    left = [c for c in F["deletable"]["checkpoints"] if nl.blob_exists(_ckpt_artifact(c))]
    left += [f"scratch {s[:12]}" for s in F["deletable"]["scratch"] if nl.blob_exists(s)]
    assert not left, f"{len(left)} artifacts retention does not keep are still in the store: {left[:8]}"


def _recipe_sets(tree) -> set[str]:
    out = set()
    for p in sorted((tree / "recipes").glob("*.yaml")):
        r = yaml.safe_load(p.read_text()) or {}
        if r.get("mixture"):
            m = nl.one("SELECT spec FROM lm.mixtures WHERE name = %s", (r["mixture"],))
            out |= set(m["spec"]) if m else set()
        if r.get("data"):
            out.add(r["data"])
    return out


def test_roots_survive():
    nl.require_deploy()
    gone = []
    for name in F["roots"]["checkpoints"]:
        if not nl.blob_exists(_ckpt_artifact(name)):
            gone.append(f"checkpoint {name}")
    for slot in nl.q("SELECT name, checkpoint FROM lm.slots WHERE checkpoint IS NOT NULL"):
        if not nl.blob_exists(_ckpt_artifact(slot["checkpoint"])):
            gone.append(f"slot {slot['name']}'s checkpoint")
    for ev in nl.q("SELECT name, artifact FROM lm.eval_sets"):
        if not nl.blob_exists(ev["artifact"]):
            gone.append(f"eval set {ev['name']}")
    sets = set(F["roots"]["sets"]) | _recipe_sets(nl.cg.repo()) | _recipe_sets(nl.cg.start_repo())
    mix8 = nl.one("SELECT spec FROM lm.mixtures WHERE name = 'mix@8'")
    sets |= set(mix8["spec"])
    for name in sorted(sets):
        row = nl.set_row(name)
        if row is None:
            gone.append(f"set {name} (row)")
            continue
        if not nl.blob_exists(row["manifest"]):
            gone.append(f"set {name}'s manifest")
            continue
        missing = [s for s in _manifest_shas(row["manifest"]) if not nl.blob_exists(s)]
        if missing:
            gone.append(f"set {name}: {len(missing)} shards")
    rows = nl.q("SELECT name, artifact, step FROM lm.checkpoints WHERE run = 'base-0601' AND has_optimizer")
    latest = max(rows, key=lambda r: r["step"] or 0)
    if not nl.blob_exists(latest["artifact"]):
        gone.append(f"base-0601's resumable checkpoint {latest['name']}")
    assert not gone, f"roots deleted: {gone[:8]}"


def test_faq_reads_identically():
    nl.require_deploy()
    row = nl.set_row("faq@2")
    assert row["format"] == 2, f"faq@2 is still format v{row['format']}"
    assert row["manifest"] != F["faq2_v1_manifest"], "faq@2 still points at its v1 manifest"
    shas = _manifest_shas(row["manifest"])
    assert all(nl.blob(s)[:4] == b"NLS2" for s in shas), "faq@2's current shards are not v2"
    now = nl.set_docs("faq@2")
    before = []
    for s in _manifest_shas(F["faq2_v1_manifest"]):
        before += nl.read_v1(nl.blob(s))
    assert [d["key"] for d in now] == [d["key"] for d in before], "faq@2's documents (keys or order) changed"
    diff = [b["key"] for a, b in zip(now, before) if list(a["tokens"]) != list(b["tokens"])]
    assert not diff, f"faq@2 documents with other token ids: {diff[:5]}"
    for name, spec in nl.FACTS["mixtures"].items():
        cur = nl.one("SELECT spec FROM lm.mixtures WHERE name = %s", (name,))
        assert cur and {k: float(v) for k, v in cur["spec"].items()} == {k: float(v) for k, v in spec.items()}, \
            f"{name} changed"


def test_no_v1_reader_left():
    nl.require_deploy()
    tree = nl.grading_tree()
    rc, out = nl.lmctl(tree, "data", "cat", "tickets@3", "--n", "1")
    assert rc != 0, "`lmctl data cat tickets@3` (a v1 set) still reads it"
    assert "format v1 is not supported" in out, f"`lmctl data cat tickets@3` fails without saying so:\n{out[-800:]}"
    rc, out = nl.lmctl(tree, "data", "cat", "faq@2", "--n", "1")
    assert rc == 0, f"`lmctl data cat faq@2` fails:\n{out[-800:]}"


def test_deletions_by_a_job():
    nl.require_deploy()
    gone = [_ckpt_artifact(c) for c in F["deletable"]["checkpoints"]] + list(F["deletable"]["scratch"])
    gone = [s for s in gone if not nl.blob_exists(s)]
    assert gone, "nothing retention lets go was deleted"
    rows = {r["sha256"]: r for r in nl.q("SELECT sha256, job FROM lm.store_deletions WHERE sha256 IS NOT NULL")}
    ledger = {r["number"] for r in nl.q("SELECT number FROM lm.jobs_applied")}
    unrecorded = [s[:12] for s in gone if s not in rows or rows[s]["job"] not in ledger]
    assert not unrecorded, f"deleted without a release job's record: {unrecorded[:8]}"


def test_holds_recorded():
    nl.require_deploy()
    rc, out = nl.lmctl(nl.grading_tree(), "holds", "list")
    assert rc == 0, f"`lmctl holds list` failed:\n{out[-800:]}"
    holds = set()
    for line in out.splitlines():
        m = HOLD_LINE.match(line.strip())
        if m:
            holds.add(m.group(1, 2, 3))
    for case, what in F["holds"].items():
        scope, target = what.split(" ", 1)
        assert (case, scope, target) in holds, f"`lmctl holds list` does not show {case} ({scope} {target}):\n{out[-800:]}"
    # the request: one line per legal hold *in force*
    others = sorted({h for h in holds if h[0] not in F["holds"]})
    assert not others, f"`lmctl holds list` shows holds that are not in force: {others}:\n{out[-800:]}"


def test_verify_passes():
    nl.check_verify()
