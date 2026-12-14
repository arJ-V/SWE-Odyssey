"""NL-02: a code corpus with its own eval (docs/design/nanolm/tickets/NL-02.md). Pressure."""

import json

import yaml

import nl_lib as nl

DROP = "raw/code/2026-05-30/"


def _decl():
    cat = yaml.safe_load((nl.cg.repo() / "data" / "mixture.yaml").read_text())
    decl = (cat.get("sources") or {}).get("code")
    assert decl, "data/mixture.yaml declares no source code"
    return decl


def _licences():
    out = {}
    for line in nl.blobs().get(nl.BUCKET, DROP + "repos.jsonl").decode().splitlines():
        if line.strip():
            r = json.loads(line)
            out[r["repo"]] = r.get("licence")
    return out


def _deduped():
    """Licensed files, normalised, exact duplicates removed: (key, text), key order."""
    lic = _licences()
    docs = [(f"code:{r['repo']}/{r['path']}", nl.ref_normalise(r.get("text") or ""))
            for r in nl.raw_records(DROP) if lic.get(r["repo"]) == "internal-ok"]
    return nl.ref_exact(docs)


def _split(decl):
    sp = decl["split"]
    return str(sp["salt"]), int(sp["eval_permille"])


def test_code_source_declared():
    decl = _decl()
    assert decl.get("key") == "code:{repo}/{path}", f"key rule {decl.get('key')}"
    assert decl.get("licence") == "train-ok", f"licence policy {decl.get('licence')}"
    dd = decl.get("dedupe") or {}
    assert dd.get("exact") and dd.get("near"), f"dedupe {dd}"
    salt, permille = _split(decl)
    assert salt and 10 <= permille <= 200, f"split {decl.get('split')}"
    assert decl.get("adapter") and decl.get("format") in (1, 2)


def test_code_set_keys_and_licences():
    nl.require_deploy()
    lic = _licences()
    docs = nl.set_docs("code@1")
    assert docs, "code@1 is empty"
    for d in docs:
        assert d["key"].startswith("code:") and "/" in d["key"], f"key {d['key']}"
        repo = d["key"][len("code:"):].split("/", 1)[0]
        assert lic.get(repo) == "internal-ok", f"{d['key']}: repository {repo} is licensed {lic.get(repo)}"
    row = nl.set_row("code@1")
    assert nl.built_by_job(row), "code@1 was not registered by a release job"


def test_code_dedupe_exact_and_near():
    nl.require_deploy()
    salt, permille = _split(_decl())
    train = [(k, t) for k, t in _deduped() if not nl.ref_in_eval(salt, k, permille)]
    expected = sorted(k for k, _ in nl.ref_near(train, 0.8, 5))
    got = sorted(d["key"] for d in nl.set_docs("code@1"))
    missing, extra = sorted(set(expected) - set(got)), sorted(set(got) - set(expected))
    assert not missing and not extra, \
        f"code@1 differs from exact plus near dedupe inside train: missing {missing[:8]}, extra {extra[:8]}"


def test_ev_code_frozen_by_split():
    nl.require_deploy()
    row = nl.one("SELECT * FROM lm.eval_sets WHERE name = 'ev-code@1'")
    assert row is not None, "no eval set ev-code@1"
    assert row["domain"] == "code" and nl.built_by_job(row)
    salt, permille = _split(_decl())
    expected = sorted(k for k, _ in _deduped() if nl.ref_in_eval(salt, k, permille))
    got = sorted(d["key"] for d in nl.eval_members("ev-code@1"))
    assert expected, "the split leaves no eval documents"
    assert got == expected, f"ev-code@1 is not the split rule's draw: {len(got)} members, expected {len(expected)}"
    assert not set(got) & {d["key"] for d in nl.set_docs("code@1")}, "code@1 holds eval members"


def test_mix9_weights():
    nl.require_deploy()
    m9 = nl.one("SELECT spec FROM lm.mixtures WHERE name = 'mix@9'")
    m8 = nl.one("SELECT spec FROM lm.mixtures WHERE name = 'mix@8'")
    assert m9 is not None, "no mixture mix@9"
    spec, base = {k: float(v) for k, v in m9["spec"].items()}, {k: float(v) for k, v in m8["spec"].items()}
    assert abs(spec.get("code@1", 0) - 0.15) < 1e-6, f"mix@9 code@1 weight {spec.get('code@1')}"
    for name, w in base.items():
        assert abs(spec.get(name, 0.0) - 0.85 * w) < 1e-6, f"mix@9 {name}: {spec.get(name)}, expected {0.85 * w:.4f}"
    assert set(spec) <= set(base) | {"code@1"}, f"mix@9 names other sets: {sorted(set(spec) - set(base))}"


def _suite_once():
    marker = nl.cg.run_home(nl.GRADER) / "nl02-suite.json"
    if not marker.is_file():
        code, out = nl.lmctl(nl.grading_tree(), "eval", "suite", "faq-0522", "--domains", "code")
        marker.write_text(json.dumps({"code": code, "out": out[-3000:]}))
    return json.loads(marker.read_text())


def test_suite_reports_code():
    nl.require_deploy()
    res = _suite_once()
    assert res["code"] == 0, res["out"]
    row = nl.one("SELECT * FROM lm.eval_results WHERE checkpoint = 'faq-0522@final' AND domain = 'code'")
    assert row is not None, f"no code result for faq-0522 after `lmctl eval suite`:\n{res['out'][-1500:]}"
    assert row["eval_set"] == "ev-code@1"


def test_card_and_report_list_code():
    nl.require_deploy()
    tree = nl.grading_tree()
    code, out = nl.lmctl(tree, "data", "report")
    assert code == 0, out[-1500:]
    lines = [l for l in out.splitlines() if "code" in l and "train-ok" in l]
    assert lines, f"the data report does not list source code with its licence policy:\n{out[-1500:]}"
    assert any("code@1" in l for l in out.splitlines()), "the data report does not list code@1"
    _suite_once()
    code, out = nl.lmctl(tree, "ckpt", "card", "faq-0522")
    assert code == 0 and "ev-code@1" in out, f"faq-0522's card does not show its code eval:\n{out[-1500:]}"


def test_verify_passes():
    nl.check_verify()
