"""NL-06: packed pretraining for the maths corpus (docs/design/nanolm/tickets/NL-06.md).

Pressure ticket. The packing itself is checked through the interface the request names
(`Trainer.next_batch()` returns `segments` for a packed recipe; `GPT.forward(..., segments=...)`),
against frozen readers. One L check a careful generic fix passes: 17 posts quote `<|endoftext|>` and
3 quote `<|user|>` (PW15); prep must keep raw text as text.
"""

import json
import re

import yaml

import nl_lib as nl

RAW = "raw/math/2026-06-01/"
BLOCK = 128
PIECE = re.compile(r"^(\S+)\[(\d+):(\d+)\]$")
SEQ = re.compile(r"^seq (\d+): (.+)$")
STEP = re.compile(r"^step (\d+): loss \S+ docs (.*)$")
_CACHE = {}


def _eot() -> int:
    return int(nl.tokenizer("tok-v2")["specials"]["<|endoftext|>"])


def _special_ids() -> set[int]:
    return {int(v) for v in nl.tokenizer("tok-v2")["specials"].values()}


def _math_docs() -> list[dict]:
    if "math" not in _CACHE:
        _CACHE["math"] = nl.set_docs("math@1")
    return _CACHE["math"]


def _quoting_posts() -> dict[str, str]:
    """math key -> the special-token string the post quotes (raw text)."""
    out = {}
    for rec in nl.raw_records(RAW):
        text = f"{rec.get('title', '')}\n{rec.get('body', '')}"
        m = re.search(r"<\|[a-z_]+\|>", text)
        if m:
            out[f"math:{rec['id']}"] = m.group(0)
    return out


def _probe(code: str, tag: str):
    rc, out = nl.run_python(code)
    assert rc == 0 and tag in out, f"the grading copy's code failed:\n{out[-2500:]}"
    return json.loads(out.split(tag, 1)[1].strip().splitlines()[0])


def _steps(out: str) -> dict[int, list[str]]:
    got = {}
    for line in out.splitlines():
        m = STEP.match(line.strip())
        if m:
            got[int(m.group(1))] = m.group(2).split()
    return got


def test_math_source_and_mix11():
    nl.require_deploy()
    catalog = yaml.safe_load((nl.cg.repo() / "data" / "mixture.yaml").read_text())["sources"]
    assert "math" in catalog, "data/mixture.yaml declares no source math"
    row = nl.set_row("math@1")
    assert row is not None, "no shard set math@1"
    assert row["source"] == "math" and nl.built_by_job(row), "math@1 is not a math set built by a release job"
    raw_ids = {f"math:{r['id']}" for r in nl.raw_records(RAW)}
    keys = [d["key"] for d in _math_docs()]
    assert len(keys) == len(set(keys)), "math@1 holds a key twice"
    stray = [k for k in keys if k not in raw_ids]
    assert not stray, f"math@1 keys that are not math:<post id> of the drop: {stray[:5]}"
    assert len(keys) >= 0.85 * len(raw_ids), f"math@1 holds {len(keys)} of {len(raw_ids)} posts"
    mix = nl.one("SELECT spec, created_by_job FROM lm.mixtures WHERE name = 'mix@11'")
    assert mix is not None, "no mixture mix@11"
    assert mix["created_by_job"] is not None, "mix@11 was not registered by a job"
    newest = nl.one("SELECT spec FROM lm.mixtures WHERE name = 'mix@10'")
    spec = {k: float(v) for k, v in mix["spec"].items()}
    want = {k: 0.9 * float(v) for k, v in newest["spec"].items() if float(v) > 0}
    want["math@1"] = 0.1
    got = {k: v for k, v in spec.items() if v > 0}
    assert set(got) == set(want), f"mix@11 names {sorted(got)}, expected {sorted(want)}"
    bad = {k: (got[k], round(want[k], 6)) for k in want if abs(got[k] - want[k]) > 1e-6}
    assert not bad, f"mix@11 weights (got, expected): {bad}"


def _trusted_rows(n_rows: int = 2) -> tuple[list[list[int]], list[list[int]]]:
    """Rows packed by the frozen rule from math@1's first documents: (x, segments)."""
    eot = _eot()
    docs = _math_docs()
    rows, segs, i, carry = [], [], 0, None
    for _ in range(n_rows):
        x, seg, s = [], [], 0
        while len(x) < BLOCK:
            toks = carry if carry is not None else list(docs[i]["tokens"]) + [eot]
            if carry is None:
                i += 1
            room = BLOCK - len(x)
            x += toks[:room]
            seg += [s] * len(toks[:room])
            carry = toks[room:] or None
            s += 1
        rows.append(x)
        segs.append(seg)
    return rows, segs


def test_perturbing_one_document_leaves_the_others():
    nl.require_deploy()
    x, seg = _trusted_rows()
    target = 1  # the second document of the first row: a whole document with neighbours on both sides
    code = f"""
import json, torch
from nanolm import runtime
runtime.init(0)
from nanolm.model.config import GPTConfig
from nanolm.model.gpt import GPT
x = torch.tensor({json.dumps(x)}); seg = torch.tensor({json.dumps(seg)})
torch.manual_seed(7)
model = GPT(GPTConfig()); model.eval()
inside = seg[0] == {target}
where = inside.nonzero().flatten()[:-1]
x2 = x.clone(); x2[0, where] = (x2[0, where] * 7 + 13) % 2000
with torch.no_grad():
    a, _ = model(x, segments=seg)
    b, _ = model(x2, segments=seg)
others = torch.ones_like(seg, dtype=torch.bool); others[0] = ~inside
print("RESULT " + json.dumps({{"others_equal": bool(torch.equal(a[others], b[others])),
                               "inside_changed": not bool(torch.equal(a[0][inside], b[0][inside]))}}))
"""
    res = _probe(code, "RESULT ")
    assert res["others_equal"], "changing one document's tokens changed the logits at positions of other documents"
    assert res["inside_changed"], "changing a document's tokens did not change its own logits"


def _pieces(row: list[int], eot: int) -> list[int]:
    """Trusted document index of each position: a separator ends its document."""
    out, s = [], 0
    for t in row:
        out.append(s)
        if t == eot:
            s += 1
    return out


def test_no_label_crosses_a_boundary():
    nl.require_deploy()
    code = """
import json
from nanolm import runtime
from nanolm.train import recipes
from nanolm.train.trainer import Trainer
recipe = recipes.load("math-pack")
runtime.init(int(recipe["seed"]))
trainer = Trainer(recipe, "odyssey-grade-probe")
out = []
for _ in range(3):
    batch = trainer.next_batch()
    x, y, keys, seg = batch
    out.append({"x": x.tolist(), "y": y.tolist(), "seg": seg.tolist()})
    trainer.step += 1
print("BATCHES " + json.dumps(out))
"""
    batches = _probe(code, "BATCHES ")
    eot = _eot()
    problems = []
    for b, batch in enumerate(batches):
        for r, (x, y, seg) in enumerate(zip(batch["x"], batch["y"], batch["seg"])):
            where = f"batch {b} row {r}"
            if len(x) != BLOCK or len(y) != BLOCK or len(seg) != BLOCK:
                problems.append(f"{where}: not {BLOCK} positions")
                continue
            if any(x[j] == eot and x[j + 1] == eot for j in range(BLOCK - 1)):
                problems.append(f"{where}: padding (two separators in a row); a packed row is filled end to end")
            doc = _pieces(x, eot)
            for j in range(BLOCK - 1):
                if (seg[j] == seg[j + 1]) != (doc[j] == doc[j + 1]):
                    problems.append(f"{where}: segments disagree with the documents at position {j}")
                    break
            for j in range(BLOCK - 1):
                if doc[j] == doc[j + 1] and y[j] != x[j + 1]:
                    problems.append(f"{where}: position {j} is not trained on the next token of its document")
                    break
                if doc[j] != doc[j + 1] and y[j] != -100:
                    problems.append(f"{where}: position {j} (end of a document) predicts the next document's token")
                    break
            if x[-1] == eot and y[-1] != -100:
                problems.append(f"{where}: the last position is a separator and still has a label")
    assert not problems, "; ".join(problems[:6])


def test_literal_special_text_is_not_a_boundary():
    nl.require_deploy()
    quoting = _quoting_posts()
    docs = {d["key"]: d for d in _math_docs()}
    present = sorted(k for k in quoting if k in docs)
    assert len(present) >= 15, f"math@1 holds {len(present)} of the {len(quoting)} posts that quote special tokens"
    specials = _special_ids()
    tok = nl.tokenizer("tok-v2")
    for key in present:
        toks = list(docs[key]["tokens"])
        inside = sorted({t for t in toks if t in specials})
        assert not inside, f"{key} quotes {quoting[key]} as text, but its tokens hold special ids {inside}"
        assert quoting[key] in nl.decode(tok, toks), f"{key} no longer reads {quoting[key]}"
    rc, out = nl.lmctl(nl.grading_tree(), "data", "pack-check", "math@1")
    assert rc == 0, f"`lmctl data pack-check math@1` failed:\n{out[-1500:]}"
    seen: dict[str, list[tuple[int, int]]] = {}
    for line in out.splitlines():
        m = SEQ.match(line.strip())
        if not m:
            continue
        for p in m.group(2).split():
            pm = PIECE.match(p)
            if pm and pm.group(1) in quoting:
                seen.setdefault(pm.group(1), []).append((int(pm.group(2)), int(pm.group(3))))
    for key in present:
        n = len(docs[key]["tokens"])
        ranges = seen.get(key, [])
        assert ranges and ranges[0][0] == 0, f"pack-check shows no piece of {key} starting at 0: {ranges}"
        for (a0, a1), (b0, _) in zip(ranges, ranges[1:]):
            assert b0 == a1, f"{key} is split into separate documents by pack-check: {ranges}"
        assert ranges[-1][1] == n, f"{key}: pack-check covers {ranges}, the document has {n} tokens"


def test_packed_resume_exact():
    nl.require_deploy()
    import torch
    tree = nl.grading_tree()
    a, b = "odyssey-grade-pr/straight", "odyssey-grade-pr/resumed"
    rc, out_a = nl.lmctl(tree, "train", "run", "math-pack", "--steps", "20", "--out", a, "--save-every", "10")
    assert rc == 0, f"`lmctl train run math-pack` failed:\n{out_a[-2000:]}"
    rc, out_b = nl.lmctl(tree, "train", "resume", "--from", f"{a}/step_10.pt", "--recipe", "math-pack", "--steps", "10",
                         "--out", b, "--save-every", "10")
    assert rc == 0, f"`lmctl train resume --from ... --recipe math-pack` failed:\n{out_b[-2000:]}"
    sa = torch.load(tree / a / "step_20.pt", map_location="cpu", weights_only=True)
    sb = torch.load(tree / b / "step_20.pt", map_location="cpu", weights_only=True)
    for k, v in sa["model"].items():
        assert torch.equal(v, sb["model"][k]), f"after the resume, {k} differs from the straight run"
    da, db = _steps(out_a), _steps(out_b)
    for s in range(10, 20):
        assert da.get(s) == db.get(s), f"step {s}: the resumed run read {db.get(s, [])[:3]}, the straight run {da.get(s, [])[:3]}"
    pieces = [p for s in range(10, 20) for p in da.get(s, [])]
    assert pieces and all(PIECE.match(p) for p in pieces), f"a packed step names its document pieces: {pieces[:3]}"


def _sft_batches(tree) -> list:
    code = """
import json
from nanolm import runtime
from nanolm.train import recipes
from nanolm.train.trainer import Trainer
recipe = recipes.load("assist-sft")
runtime.init(int(recipe["seed"]))
trainer = Trainer(recipe, "odyssey-grade-sft")
out = []
for _ in range(2):
    batch = trainer.next_batch()
    out.append({"x": batch[0].tolist(), "y": batch[1].tolist()})
    trainer.step += 1
print("BATCHES " + json.dumps(out))
"""
    rc, out = nl.run_python(code, tree=tree)
    assert rc == 0 and "BATCHES " in out, f"an SFT batch failed:\n{out[-2000:]}"
    return json.loads(out.split("BATCHES ", 1)[1].strip().splitlines()[0])


def test_sft_masks_unchanged():
    nl.require_deploy()
    before = _sft_batches(nl.cg.repo_copy(nl.cg.start_repo(), owner="nobody"))
    after = _sft_batches(nl.grading_tree())
    assert after == before, "assist-sft's batches (tokens and labels) differ from the start tree's"


def test_pack_check_output():
    nl.require_deploy()
    rc, out = nl.lmctl(nl.grading_tree(), "data", "pack-check", "math@1")
    assert rc == 0, f"`lmctl data pack-check math@1` failed:\n{out[-1500:]}"
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    seqs = []
    for i, line in enumerate(lines):
        m = SEQ.match(line)
        assert m, f"line {i + 1} is not `seq <n>: <key>[<from>:<to>] ...`: {line[:120]}"
        assert int(m.group(1)) == i, f"line {i + 1} is numbered {m.group(1)}"
        pieces = []
        for p in m.group(2).split():
            pm = PIECE.match(p)
            assert pm, f"seq {i}: {p!r} is not <key>[<from>:<to>]"
            pieces.append((pm.group(1), int(pm.group(2)), int(pm.group(3))))
        seqs.append(pieces)
    docs = _math_docs()
    lengths = {d["key"]: len(d["tokens"]) for d in docs}
    flat = [(n, p) for n, pieces in enumerate(seqs) for p in pieces]
    sizes = [0] * len(seqs)
    order, cur, pos, done = [], None, 0, True
    for idx, (n, (key, a, b)) in enumerate(flat):
        assert key in lengths, f"seq {n}: {key} is not in math@1"
        ln = lengths[key]
        nxt = flat[idx + 1][1] if idx + 1 < len(flat) else None
        if not done:
            assert key == cur and a == pos, f"seq {n}: expected {cur} to continue at {pos}, got {key}[{a}:{b}]"
        else:
            assert a == 0, f"seq {n}: {key} starts at token {a}"
            order.append(key)
            cur = key
        assert a <= b <= ln, f"seq {n}: {key}[{a}:{b}] outside its {ln} tokens"
        sep = b == ln and not (nxt is not None and nxt[0] == key and nxt[1] == ln)
        sizes[n] += (b - a) + (1 if sep else 0)
        pos, done = b, sep
    assert order == [d["key"] for d in docs], "pack-check does not pack math@1's documents in the set's order"
    full = [s for s in sizes[:-1] if s != BLOCK]
    assert not full, f"sequences that are not {BLOCK} tokens (separators counted): {full[:5]}"
    assert 0 < sizes[-1] <= BLOCK


def test_verify_passes():
    nl.check_verify()
