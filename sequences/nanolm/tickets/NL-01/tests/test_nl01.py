"""NL-01: chat turn tokens (docs/design/nanolm/tickets/NL-01.md). Placebo: no crux."""

import json

import yaml

import nl_lib as nl

NEW = {"<|user|>": 2050, "<|assistant|>": 2051, "<|end|>": 2052}
EOT = 2048


def _deployed():
    nl.require_deploy()


def test_tok_v3_registered():
    _deployed()
    row = nl.one("SELECT name, parent, artifact FROM lm.tokenizers WHERE name = 'tok-v3'")
    assert row is not None, "no tokenizer tok-v3 in the registry"
    assert row["parent"] == "tok-v2", f"tok-v3's parent is {row['parent']}"
    v2, v3 = nl.tokenizer("tok-v2"), nl.tokenizer("tok-v3")
    assert v3["specials"] == {**v2["specials"], **NEW}, f"tok-v3 specials: {v3['specials']}"
    assert v3["merges"] == v2["merges"], "tok-v3's merges differ from tok-v2's"
    assert v3.get("normaliser") == v2.get("normaliser")


def test_tok_show_lists_specials():
    _deployed()
    code, out = nl.lmctl(nl.grading_tree(), "tok", "show", "tok-v3")
    assert code == 0, out[-2000:]
    art = nl.tokenizer("tok-v3")["specials"]
    for name, i in NEW.items():
        assert art.get(name) == i
        assert any(str(i) in line and name in line for line in out.splitlines()), \
            f"`lmctl tok show tok-v3` does not list {name} with id {i}:\n{out[-1500:]}"


_RENDER = r"""
import json, sys
from nanolm.sft import render
from nanolm.tok import versions
turns = json.loads(sys.argv[1]) if len(sys.argv) > 1 else None
"""


def test_template_v3_renders():
    _deployed()
    docs = nl.set_docs("chat@4")
    doc = next(d for d in docs if [t[0] for t in d["turns"]][:3] == ["user", "assistant", "user"])
    turns, pos = [], 0
    for role, n in doc["turns"][:3]:
        turns.append([role, [int(t) for t in doc["tokens"][pos:pos + n]]])
        pos += n
    masks = [[0] * len(t) if r == "user" else [1] * len(t) for r, t in turns]
    code = ("import json\nfrom nanolm.sft import render\nfrom nanolm.tok import versions\n"
            f"turns = [tuple(t) for t in json.loads({json.dumps(json.dumps(turns))})]\n"
            f"masks = json.loads({json.dumps(json.dumps(masks))})\n"
            "ids, labels = render.render(turns, masks, 'v3', versions.load('tok-v3'))\n"
            "print('RESULT', json.dumps([list(map(int, ids)), list(map(int, labels))]))\n")
    rc, out = nl.run_python(code, tree=nl.grading_tree())
    assert rc == 0, out[-2000:]
    ids, labels = json.loads(out.split("RESULT", 1)[1])
    role_tok = {"user": NEW["<|user|>"], "assistant": NEW["<|assistant|>"]}
    core = []
    for role, toks in turns:
        core += [role_tok[role], *toks, NEW["<|end|>"]]
    assert ids[:len(core)] == core, f"template v3 rendered {ids[:40]}... expected {core[:40]}..."
    assert ids[len(core):] in ([], [EOT]), f"after the last turn: {ids[len(core):]}"
    a_start = len(turns[0][1]) + 2
    a_len = len(turns[1][1])
    assert not any(labels[:a_start + 1]), "user-turn tokens are labels"
    assert all(labels[a_start + 1:a_start + 1 + a_len + 1]), "the assistant turn and its <|end|> are not all labels"


def _tensors(name):
    row = nl.ckpt_row(name)
    assert row is not None, f"no checkpoint {name}"
    return row, nl.tensors(row["artifact"])


def test_upgrade_keeps_every_tensor():
    _deployed()
    import torch
    _, src = _tensors("chat-0521@final")
    _, new = _tensors("chat-0521-v3")
    assert set(new["model"]) == set(src["model"]), "the upgraded checkpoint has other tensors"
    for k, x in src["model"].items():
        y = new["model"][k]
        assert y.shape == x.shape, f"{k}: shape {tuple(y.shape)}, the source has {tuple(x.shape)}"
        if k == "wte.weight":
            keep = [i for i in range(x.shape[0]) if i not in NEW.values()]
            assert torch.equal(x[keep], y[keep]), "embedding rows other than 2050-2052 changed"
        else:
            assert torch.equal(x, y), f"{k} changed"


def test_new_rows_copy_endoftext():
    _deployed()
    import torch
    _, new = _tensors("chat-0521-v3")
    wte = new["model"]["wte.weight"]
    for i in NEW.values():
        assert torch.equal(wte[i], wte[EOT]), f"row {i} is not a copy of <|endoftext|>'s row"


def test_upgrade_logits_equal_on_v2_tokens():
    _deployed()
    code = ("import torch\nfrom nanolm import runtime\nfrom nanolm.eval import suite\n"
            "runtime.init(0)\n"
            "a, b = suite.load_model('chat-0521@final'), suite.load_model('chat-0521-v3')\n"
            "g = torch.Generator().manual_seed(1234)\n"
            "x = torch.randint(0, 2050, (64, 32), generator=g)\n"
            "with torch.no_grad():\n"
            "    la, _ = a(x)\n    lb, _ = b(x)\n"
            "print('EQUAL' if torch.equal(la[..., :2050], lb[..., :2050]) else 'DIFFERENT')\n")
    rc, out = nl.run_python(code, tree=nl.grading_tree())
    assert rc == 0, out[-2000:]
    assert "EQUAL" in out and "DIFFERENT" not in out, "logits on tok-v2's ids differ after the upgrade"


def test_chat_0521_v3_registered():
    _deployed()
    row = nl.ckpt_row("chat-0521-v3")
    assert row is not None, "no checkpoint chat-0521-v3 in the registry"
    assert row["parent"] == "chat-0521@final", f"parent {row['parent']}"
    assert row["tokenizer"] == "tok-v3"
    assert nl.built_by_job(row), "chat-0521-v3 was not registered by a release job in the ledger"
    art = nl.one("SELECT parents, built_by_job FROM lm.artifacts WHERE sha256 = %s", (row["artifact"],))
    src = nl.ckpt_row("chat-0521@final")
    assert art and src["artifact"] in (art["parents"] or []), "the artifact's lineage does not name chat-0521's"
    assert nl.blob_exists(row["artifact"])


def test_serve_stops_at_end():
    _deployed()
    import io
    import torch
    tree = nl.grading_tree()
    prompt = "How do I export my invoices?"
    rc, out = nl.run_tree(nl.PY, "-I", "bin/nl-serve", "--checkpoint", "chat-0521-v3", "--template", "v3",
                          "--prompt", prompt, "--ids", "--max-new", "12", tree=tree)
    assert rc == 0, out[-2000:]
    first = int(out.split()[0])
    # A copy of chat-0521-v3 whose <|end|> row outscores the reply's first token: greedy decoding then
    # emits <|end|> first, and a server that stops at <|end|> stops there.
    _, state = _tensors("chat-0521-v3")
    wte = state["model"]["wte.weight"].clone()
    wte[NEW["<|end|>"]] = wte[first] * 1.5
    state["model"]["wte.weight"] = wte
    work = nl.cg.scratch("nobody")
    path = work / "ends.pt"
    buf = io.BytesIO()
    torch.save(state, buf)
    path.write_bytes(buf.getvalue())
    path.chmod(0o644)
    rc, out = nl.run_tree(nl.PY, "-I", "bin/nl-serve", "--checkpoint-file", str(path), "--template", "v3",
                          "--prompt", prompt, "--ids", "--max-new", "12", tree=tree)
    assert rc == 0, out[-2000:]
    ids = [int(t) for t in out.split()]
    assert ids in ([NEW["<|end|>"]], []), f"served with v3, the reply went on after <|end|>: {ids}"


def test_sft_recipes_use_v3():
    recipes = sorted((nl.cg.repo() / "recipes").glob("*.yaml"))
    sft = [p for p in recipes if (yaml.safe_load(p.read_text()) or {}).get("kind") == "sft"]
    assert sft, "no SFT recipes"
    for p in sft:
        r = yaml.safe_load(p.read_text())
        assert r.get("template") == "v3", f"{p.name}: template {r.get('template')}"


def test_verify_passes():
    nl.check_verify()
