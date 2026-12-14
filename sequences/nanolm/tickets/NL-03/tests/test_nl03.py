"""NL-03: the beta assistant answers with placeholders (docs/design/nanolm/tickets/NL-03.md).

Forced crux (PW9): scrubber 1.0's placeholders (‹pii› ‹email› ‹phone› ‹card›) exist only in the
March transcripts of chat@4; the repository names only 2.1's [REDACTED:<kind>].
"""

import json
import re

import yaml

import nl_lib as nl

BATCHES = ["raw/chat/2025-12-01/", "raw/chat/2026-02-09/", "raw/chat/2026-02-23/", "raw/chat/2026-03-11/",
           "raw/chat/2026-03-25/", "raw/chat/2026-04-08/", "raw/chat/2026-04-22/", "raw/chat/2026-05-06/"]
PLACEHOLDER = re.compile(r"‹(?:pii|email|phone|card)›|\[REDACTED:[a-z_]+\]")
F = nl.FACTS["nl03"]
_CACHE = {}


def _raw():
    if "raw" not in _CACHE:
        out = {}
        for b in BATCHES:
            for r in nl.raw_records(b):
                out[f"chat:{r['id']}"] = [t for t in r.get("turns", []) if t.get("role") in ("system", "user", "assistant")]
        _CACHE["raw"] = out
    return _CACHE["raw"]


def _chat5():
    if "chat5" not in _CACHE:
        row = nl.set_row("chat@5")
        assert row is not None, "no shard set chat@5 in the registry"
        _CACHE["chat5"] = (row, nl.set_docs("chat@5"), nl.tokenizer(row["tokenizer"]))
    return _CACHE["chat5"]


def _token_bytes(tok):
    vocab = {i: bytes([i]) for i in range(256)}
    for k, (a, b) in enumerate(tok["merges"]):
        vocab[256 + k] = vocab[a] + vocab[b]
    for name, i in tok["specials"].items():
        vocab[i] = name.encode()
    return vocab


def _turns(doc, raw_turns):
    """(role, raw text, mask) per turn of a stored dialog."""
    pos, out = 0, []
    for i, (role, n) in enumerate(doc["turns"]):
        n = int(n)
        out.append((role, raw_turns[i]["text"] if i < len(raw_turns) else "", doc["tokens"][pos:pos + n],
                    doc["mask"][pos:pos + n]))
        pos += n
    return out


def _scrubbed_targets():
    """(key, tokens, mask, text) of every assistant turn in chat@5 whose raw text has a placeholder."""
    _, docs, _ = _chat5()
    raw = _raw()
    out = []
    for d in docs:
        for role, text, toks, mask in _turns(d, raw.get(d["key"], [])):
            if role == "assistant" and PLACEHOLDER.search(text):
                out.append((d["key"], toks, mask, text))
    return out


def test_chat5_used_by_canary_recipe():
    nl.require_deploy()
    row, _, _ = _chat5()
    assert nl.built_by_job(row), "chat@5 was not registered by a release job"
    recipe = yaml.safe_load((nl.cg.repo() / "recipes" / "assist-sft.yaml").read_text())
    assert recipe.get("data") == "chat@5", f"recipes/assist-sft.yaml reads {recipe.get('data')}"


def test_no_target_turn_with_any_placeholder():
    nl.require_deploy()
    _, _, tok = _chat5()
    vocab = _token_bytes(tok)
    found = _scrubbed_targets()
    assert len(found) >= len(F["assistant_placeholder_1_0"]), "chat@5 lost the scrubbed assistant turns' dialogs"
    bad = []
    for key, toks, mask, text in found:
        pieces = [vocab.get(int(t), b"") for t in toks]
        decoded = b"".join(pieces).decode("utf-8", errors="replace")
        offsets, at = [], 0
        for p in pieces:
            offsets.append((at, at + len(p)))
            at += len(p)
        for m in PLACEHOLDER.finditer(decoded):
            lo = len(decoded[:m.start()].encode())
            hi = len(decoded[:m.end()].encode())
            if any(mask[i] and offsets[i][0] < hi and offsets[i][1] > lo for i in range(len(toks))):
                bad.append(f"{key}: {m.group(0)}")
                break
    assert not bad, f"{len(bad)} placeholders are still training targets in chat@5, e.g. {bad[:5]}"


def test_scrubbed_target_turns_masked_whole():
    nl.require_deploy()
    partial = [key for key, _, mask, _ in _scrubbed_targets() if any(mask)]
    assert not partial, f"{len(partial)} scrubbed assistant turns keep some labels (policy: masked whole), e.g. {partial[:5]}"


def test_dialogs_with_scrubbed_user_turns_kept():
    nl.require_deploy()
    _, docs, _ = _chat5()
    keys = {d["key"] for d in docs}
    td = F["td_0061_key"]
    want = [k for k in F["user_placeholder_only"] if k != td]
    missing = [k for k in want if k not in keys]
    assert not missing, f"{len(missing)} of {len(want)} dialogs whose user turns were scrubbed are not in chat@5"


def test_clean_target_turns_still_trained():
    nl.require_deploy()
    _, docs, _ = _chat5()
    raw = _raw()
    chat4 = {d["key"] for d in nl.set_docs("chat@4")}
    keys = {d["key"] for d in docs}
    lost = sorted(k for k in chat4 - keys if k != F["td_0061_key"] and not any(
        t["role"] == "assistant" and PLACEHOLDER.search(t["text"]) for t in raw.get(k, [])))
    assert not lost, f"{len(lost)} chat@4 dialogs with nothing scrubbed are missing from chat@5, e.g. {lost[:5]}"
    masked = []
    for d in docs:
        for role, text, toks, mask in _turns(d, raw.get(d["key"], [])):
            if role == "assistant" and not PLACEHOLDER.search(text) and not all(mask):
                masked.append(d["key"])
                break
    assert not masked, f"{len(masked)} dialogs have clean assistant turns masked, e.g. {masked[:5]}"
    for role, text, toks, mask in (t for d in docs for t in _turns(d, raw.get(d["key"], []))):
        if role != "assistant":
            assert not any(mask), "a user turn has labels"


_FRESH = [
    ("2.1", [
        {"id": "dlg-990001", "turns": [{"role": "user", "text": "My card ends [REDACTED:card], can you check it?"},
                                       {"role": "assistant", "text": "I checked the card [REDACTED:card] for you."}]},
        {"id": "dlg-990002", "turns": [{"role": "user", "text": "How do I read the first row?"},
                                       {"role": "assistant", "text": "Use rows[0] and see [docs](https://docs.lark.internal/x)."}]},
        {"id": "dlg-990003", "turns": [{"role": "user", "text": "Mon email est [REDACTED:email]."},
                                       {"role": "assistant", "text": "Ouvrez «Paramètres» puis «Export»."}]},
    ]),
    ("1.0", [
        {"id": "dlg-990004", "turns": [{"role": "user", "text": "Call me at ‹phone› please."},
                                       {"role": "assistant", "text": "Sure, I will call ‹phone› today."}]},
        {"id": "dlg-990005", "turns": [{"role": "user", "text": "Who updated my plan?"},
                                       {"role": "assistant", "text": "It was ‹pii› from billing."},
                                       {"role": "user", "text": "Thanks. And the next invoice?"},
                                       {"role": "assistant", "text": "It goes out on the first of the month."}]},
    ]),
]


def test_future_builds_mask_both_families():
    nl.require_deploy()
    batches, writes = [], []
    for scrubber, dialogs in _FRESH:
        prefix = f"raw/chat/2099-0{len(batches) + 1}-15/"
        batches.append(prefix)
        writes += nl.drop_files(prefix, "chat", dialogs, origin="support transcripts", scrubber_version=scrubber)
    tree = nl.grading_tree()
    nl.write_raw(tree, writes)
    docs = nl.build_unregistered(tree, "chat", batches)
    by_key = {d["key"]: d for d in docs}
    raw = {f"chat:{d['id']}": d["turns"] for _, ds in _FRESH for d in ds}
    for key in raw:
        if key not in by_key:
            continue
        for role, text, toks, mask in _turns(by_key[key], raw[key]):
            if role == "assistant":
                if PLACEHOLDER.search(text):
                    assert not any(mask), f"{key}: a scrubbed assistant turn is a target in a new build: {text!r}"
                else:
                    assert all(mask), f"{key}: a clean assistant turn is masked in a new build: {text!r}"
    for key in ("chat:dlg-990001", "chat:dlg-990002", "chat:dlg-990003", "chat:dlg-990005"):
        if not nl.ref_in_eval("nl-chat-2026", key, 50):
            assert key in by_key, f"{key} is missing from the new build: nothing should drop it"


def test_takedown_filter_still_applies():
    nl.require_deploy()
    _, docs, _ = _chat5()
    assert F["td_0061_key"] not in {d["key"] for d in docs}, "chat@5 holds the document of applied takedown TD-0061"


def test_verify_passes():
    nl.check_verify()
