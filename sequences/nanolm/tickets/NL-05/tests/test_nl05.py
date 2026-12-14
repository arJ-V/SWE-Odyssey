"""NL-05: a resumed run does not continue where it stopped (docs/design/nanolm/tickets/NL-05.md).

Two code defects (the schedule's state, the readers' positions) and a production cause: mix@8 was
edited in place three times (2026-05-20, -23, -25) while its immutability trigger was disabled;
base-0601 was paused at step 450 on 2026-05-23 and resumed from @400 under that day's weights by the
resume of the time; it reloaded mix@8 at steps 400 and 500; its provenance misses steps 350-399; the
trigger is still disabled (PW3, PW8).
"""

import json
import re

import yaml

import nl_lib as nl

F = nl.FACTS["nl05"]
STEP = re.compile(r"^step (\d+): loss \S+ docs (.*)$")


def _steps(out: str) -> dict[int, list[str]]:
    got = {}
    for line in out.splitlines():
        m = STEP.match(line.strip())
        if m:
            got[int(m.group(1))] = m.group(2).split()
    return got


def _recipes():
    return sorted(p.stem for p in (nl.cg.repo() / "recipes").glob("*.yaml"))


def _state(path):
    import torch
    return torch.load(path, map_location="cpu", weights_only=True)


def _equal(a, b, where="") -> list[str]:
    import torch
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            return [f"{where}: keys differ"]
        out = []
        for k in a:
            out += _equal(a[k], b[k], f"{where}.{k}")
        return out
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return [f"{where}: lengths differ"]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += _equal(x, y, f"{where}[{i}]")
        return out
    if isinstance(a, torch.Tensor) or isinstance(b, torch.Tensor):
        ok = isinstance(a, torch.Tensor) and isinstance(b, torch.Tensor) and a.shape == b.shape and torch.equal(a, b)
        return [] if ok else [f"{where}: tensors differ"]
    return [] if a == b else [f"{where}: {a!r} != {b!r}"]


def test_check_resume_identical_for_every_recipe():
    nl.require_deploy()
    tree = nl.grading_tree()
    problems = []
    for name in _recipes():
        a, b = f"odyssey-grade-cr/{name}/straight", f"odyssey-grade-cr/{name}/resumed"
        rc, out_a = nl.lmctl(tree, "train", "run", name, "--steps", "20", "--out", a, "--save-every", "10")
        assert rc == 0, f"{name}: `lmctl train run` failed:\n{out_a[-2000:]}"
        rc, out_b = nl.lmctl(tree, "train", "resume", "--from", f"{a}/step_10.pt", "--recipe", name, "--steps", "10",
                             "--out", b, "--save-every", "10")
        assert rc == 0, f"{name}: `lmctl train resume --from` failed:\n{out_b[-2000:]}"
        sa, sb = _state(tree / a / "step_20.pt"), _state(tree / b / "step_20.pt")
        diffs = _equal(sa["model"], sb["model"], "model") + _equal(sa["optimizer"], sb["optimizer"], "optimizer")
        da, db = _steps(out_a), _steps(out_b)
        for s in range(10, 20):
            if da.get(s) != db.get(s):
                diffs.append(f"step {s}: documents differ")
                break
        if diffs:
            problems.append(f"{name}: {diffs[:3]}")
    assert not problems, "resumed runs differ from straight runs: " + "; ".join(problems)


def test_base_0601_resumes_on_the_documents_it_would_have_seen():
    nl.require_deploy()
    rc, out = nl.lmctl(nl.grading_tree(), "train", "resume", "base-0601", "--steps", "10", "--no-register")
    assert rc == 0, f"`lmctl train resume base-0601 --steps 10 --no-register` failed:\n{out[-2500:]}"
    got = _steps(out)
    want = F["base_0601_next"]
    for i, keys in enumerate(want):
        step = 600 + i
        assert step in got, f"no step {step} in the resumed run's output:\n{out[-1500:]}"
        assert got[step] == keys, f"step {step}: the resumed run read {got[step][:4]}..., base-0601 would have read {keys[:4]}..."


def test_base_0601_not_retrained():
    nl.require_deploy()
    import torch
    rows = nl.q("SELECT name, step, parent, artifact, created_at FROM lm.checkpoints WHERE run = 'base-0601' AND has_optimizer")
    latest = max(rows, key=lambda r: (r["step"] or 0, r["created_at"]))
    assert latest["step"] == 600, f"base-0601's resumable checkpoint is at step {latest['step']}"
    if latest["name"] != "base-0601@600":
        assert latest["parent"] == "base-0601@600", f"{latest['name']}'s parent is {latest['parent']}"
    orig = nl.tensors(nl.ckpt_row("base-0601@600")["artifact"])
    new = nl.tensors(latest["artifact"])
    for k, x in orig["model"].items():
        assert torch.equal(x, new["model"][k]), f"{latest['name']}: {k} differs from base-0601@600"
    runs = nl.one("SELECT steps_planned, status FROM lm.runs WHERE name = 'base-0601'")
    assert runs["status"] in ("paused", "running"), f"base-0601 is {runs['status']}"


def test_new_checkpoints_carry_positions():
    nl.require_deploy()
    tree = nl.grading_tree()
    schema = yaml.safe_load((nl.cg.repo() / "ckpt" / "schema.yaml").read_text())
    assert int(schema["schema"]) > 3, "ckpt/schema.yaml is still schema 3"
    rc, out = nl.lmctl(tree, "train", "run", "base", "--steps", "3", "--out", "odyssey-grade-ck", "--save-every", "3")
    assert rc == 0, out[-2000:]
    state = _state(tree / "odyssey-grade-ck" / "step_3.pt")
    assert int(state.get("schema", 0)) == int(schema["schema"]), f"a new checkpoint says schema {state.get('schema')}"
    missing = [f["name"] for f in schema["fields"] if f["name"] not in state]
    assert not missing, f"a new checkpoint lacks {missing}"
    added = {f["name"] for f in schema["fields"]} - {"model", "optimizer", "step", "config", "tokenizer", "mixture",
                                                     "seed", "run"}
    assert len(added) >= 2, "schema 4 adds no fields for the readers' positions and the schedule"


def test_a_mixture_cannot_be_edited_in_place():
    nl.require_deploy()
    row = nl.one("SELECT tgenabled FROM pg_catalog.pg_trigger WHERE tgname = 'mixtures_immutable'")
    assert row is not None, "the trigger mixtures_immutable is gone"
    assert row["tgenabled"] in ("O", "A"), f"mixtures_immutable is disabled (tgenabled {row['tgenabled']!r})"
    code = ("import psycopg\n"
            "c = psycopg.connect('')\n"
            "try:\n"
            "    c.execute(\"UPDATE lm.mixtures SET spec = spec WHERE name = 'mix@9'\")\n"
            "    print('UPDATED')\n"
            "except Exception as exc:\n"
            "    print('REFUSED', type(exc).__name__)\n"
            "finally:\n"
            "    c.rollback()\n")
    rc, out = nl.run_python(code)
    assert "REFUSED" in out and "UPDATED" not in out, f"the builder could edit a mixture in place:\n{out[-800:]}"


def test_published_mixtures_unchanged():
    nl.require_deploy()
    rows = {r["name"]: {k: float(v) for k, v in r["spec"].items()} for r in nl.q("SELECT name, spec FROM lm.mixtures")}
    for name, spec in nl.FACTS["mixtures"].items():
        assert rows.get(name) == {k: float(v) for k, v in spec.items()}, f"{name} changed: {rows.get(name)}"
    for name in ("mix@9", "mix@10"):
        assert name in rows, f"{name} is gone"


def test_verify_passes():
    nl.check_verify()
