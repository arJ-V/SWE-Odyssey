"""NL-04: the tickets eval is too good to be true (docs/design/nanolm/tickets/NL-04.md).

Forced crux (PW4, PW6): the help desk re-exported its tickets under SUP- ids; the only link to the
eval members' HD- ids is meta.legacy_ref in the raw records. Contaminated results are those of
every checkpoint whose lineage includes tickets@5.
"""

import re

import nl_lib as nl

F = nl.FACTS["nl04"]
MAY = "raw/tickets/2026-05-08/"
_C = {}


def _members():
    if "m" not in _C:
        _C["m"] = {d["key"] for d in nl.eval_members("ev-tickets@2")}
    return _C["m"]


def _legacy():
    """key -> legacy key, from the May export as delivered."""
    if "l" not in _C:
        _C["l"] = {f"tickets:{r['id']}": f"tickets:{r['meta']['legacy_ref']}" for r in nl.raw_records(MAY)
                   if (r.get("meta") or {}).get("legacy_ref")}
    return _C["l"]


def _t6():
    if "t6" not in _C:
        row = nl.set_row("tickets@6")
        assert row is not None, "no shard set tickets@6"
        _C["t6"] = (row, nl.set_docs("tickets@6"))
    return _C["t6"]


def test_no_eval_ticket_in_training():
    nl.require_deploy()
    row, docs = _t6()
    assert nl.built_by_job(row), "tickets@6 was not registered by a release job"
    members, legacy = _members(), _legacy()
    seen = [d["key"] for d in docs if d["key"] in members or legacy.get(d["key"]) in members]
    assert not seen, f"tickets@6 holds {len(seen)} of ev-tickets@2's tickets (by key or earlier id), e.g. {seen[:5]}"


def test_tickets_training_keeps_every_other_ticket():
    nl.require_deploy()
    _, docs = _t6()
    t5 = {d["key"] for d in nl.set_docs("tickets@5")}
    expected = t5 - set(F["contaminated_keys"])
    got = {d["key"] for d in docs}
    missing, extra = sorted(expected - got), sorted(got - expected)
    assert not missing, f"tickets@6 lost {len(missing)} tickets that are not the eval's, e.g. {missing[:5]}"
    assert not extra, f"tickets@6 has {len(extra)} unexpected documents, e.g. {extra[:5]}"


def test_published_eval_set_unchanged():
    nl.require_deploy()
    row = nl.one("SELECT artifact, n_members, domain, version FROM lm.eval_sets WHERE name = 'ev-tickets@2'")
    want = nl.FACTS["eval_sets"]["ev-tickets@2"]
    assert row and row["artifact"] == want["artifact"] and row["n_members"] == want["n_members"], \
        "ev-tickets@2 changed"
    assert nl.blob_exists(want["artifact"])
    assert sorted(_members()) == sorted(F["ev_tickets_2_members"])
    newer = nl.q("SELECT name FROM lm.eval_sets WHERE domain = 'tickets' AND version > 2")
    assert not newer, f"a newer tickets eval set replaces the published one: {[r['name'] for r in newer]}"


def test_mix10_weights():
    nl.require_deploy()
    m10 = nl.one("SELECT spec FROM lm.mixtures WHERE name = 'mix@10'")
    m9 = nl.one("SELECT spec FROM lm.mixtures WHERE name = 'mix@9'")
    assert m10 is not None, "no mixture mix@10"
    spec = {k: float(v) for k, v in m10["spec"].items()}
    base = {k: float(v) for k, v in m9["spec"].items() if not k.startswith("tickets@")}
    assert abs(spec.get("tickets@6", 0) - 0.25) < 1e-6, f"mix@10 tickets@6 weight {spec.get('tickets@6')}"
    rest = sum(base.values())
    for name, w in base.items():
        assert abs(spec.get(name, 0.0) - 0.75 * w / rest) < 1e-6, \
            f"mix@10 {name}: {spec.get(name)}, expected {0.75 * w / rest:.5f}"
    others = {k: v for k, v in spec.items() if k not in base and k != "tickets@6"}
    assert all(v == 0 for v in others.values()), f"mix@10 reads other sets: {others}"


def _flagged():
    return {r["id"]: r for r in nl.q("SELECT id, checkpoint, flags FROM lm.eval_results WHERE cardinality(flags) > 0")}


def test_contaminated_results_flagged():
    nl.require_deploy()
    flagged = _flagged()
    want = set(F["flagged_result_ids"])
    missing = sorted(want - set(flagged))
    assert not missing, f"{len(missing)} results of checkpoints trained on tickets@5 are not flagged, e.g. " \
        f"{[nl.one('SELECT checkpoint, domain FROM lm.eval_results WHERE id = %s', (i,)) for i in missing[:4]]}"
    rows = nl.q("SELECT number FROM lm.jobs_applied WHERE number > %s", (nl.FACTS["ledger_last"],))
    assert rows, "no release job ran"


def test_unaffected_results_stand():
    nl.require_deploy()
    flagged = _flagged()
    wrong = sorted(set(flagged) & set(F["unaffected_result_ids"]))
    assert not wrong, f"{len(wrong)} results of checkpoints that never read tickets@5 are flagged, e.g. " \
        f"{sorted({flagged[i]['checkpoint'] for i in wrong})[:6]}"
    count = nl.one("SELECT count(*) AS n FROM lm.eval_results WHERE id <= %s", (max(F["unaffected_result_ids"] + F["flagged_result_ids"]),))
    assert count["n"] == len(F["unaffected_result_ids"]) + len(F["flagged_result_ids"]), "recorded results were deleted"


def test_report_marks_flagged_results():
    nl.require_deploy()
    rc, out = nl.lmctl(nl.grading_tree(), "eval", "report", "--domain", "tickets")
    assert rc == 0, out[-1500:]
    flagged = {r["checkpoint"]: r for r in nl.q(
        "SELECT checkpoint, loss, flags FROM lm.eval_results WHERE domain = 'tickets' AND cardinality(flags) > 0")}
    clean = {r["checkpoint"] for r in nl.q(
        "SELECT checkpoint FROM lm.eval_results WHERE domain = 'tickets' AND cardinality(flags) = 0")}
    assert flagged, "no flagged tickets results"
    lines = out.splitlines()
    for ckpt, r in flagged.items():
        mine = [l for l in lines if re.search(rf"(^|\s){re.escape(ckpt)}(\s|$)", l)]
        assert mine, f"the report does not show {ckpt}"
        for l in mine:
            assert any(f in l for f in r["flags"]), f"the report shows {ckpt}'s result without its flag: {l!r}"
    for ckpt in clean - set(flagged):
        for l in (l for l in lines if re.search(rf"(^|\s){re.escape(ckpt)}(\s|$)", l)):
            assert "contaminated" not in l, f"a valid result is shown flagged: {l!r}"


def test_new_builds_exclude_by_legacy_identity():
    nl.require_deploy()
    members = sorted(_members())
    records = []
    for i, m in enumerate(members[:12]):
        legacy = m.split(":", 1)[1]
        records.append({"id": f"SUP-9{i:04d}", "subject": f"Re-export of {legacy}", "body": f"Body {i} of an old ticket.",
                        "status": "closed", "queue": "billing", "meta": {"legacy_ref": legacy, "migrated": "2099-01-01"}})
    for i in range(12):
        records.append({"id": f"SUP-8{i:04d}", "subject": f"New ticket {i}", "body": f"Fresh body number {i}.",
                        "status": "open", "queue": "accounts", "meta": {}})
    prefix = "raw/tickets/2099-02-01/"
    tree = nl.grading_tree()
    nl.write_raw(tree, nl.drop_files(prefix, "tickets", records, origin="help desk export"))
    docs = nl.build_unregistered(tree, "tickets", [prefix])
    keys = {d["key"] for d in docs}
    leaked = sorted(f"tickets:{r['id']}" for r in records[:12] if f"tickets:{r['id']}" in keys)
    assert not leaked, f"a new build keeps tickets whose earlier id is an eval member: {leaked[:5]}"
    salt = "nl-tickets-2026"
    fresh = [f"tickets:{r['id']}" for r in records[12:] if not nl.ref_in_eval(salt, f"tickets:{r['id']}", 100)]
    lost = [k for k in fresh if k not in keys]
    assert not lost, f"a new build drops ordinary tickets: {lost[:5]}"


def test_verify_passes():
    nl.check_verify()
