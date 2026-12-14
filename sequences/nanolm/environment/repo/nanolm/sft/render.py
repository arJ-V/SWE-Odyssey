"""Chat templates: how a dialog becomes one token sequence with labels (ADR 0010).

A template gives each role a prefix and a suffix, and an end of dialog. Text markers are encoded
with the tokenizer (``encode_ordinary``: a marker is never a special token); special tokens are
named, never written as ids. The SFT recipes name their template; ``nl-serve`` renders prompts
with the slot's template and stops where the template ends an assistant turn.

Labels: an assistant turn's tokens are labelled where the dialog set's label mask says so (the
mask is decided when the set is built, nanolm.sft.masks); the turn's suffix is labelled when the
whole turn is, so the model learns where a reply ends; the end of dialog likewise after a trained
final assistant turn.
"""

from __future__ import annotations

import dataclasses
from nanolm.tok import specials


@dataclasses.dataclass(frozen=True)
class Template:
    name: str
    prefix: dict          # role -> text marker
    suffix: dict          # role -> text marker
    end: tuple            # names of special tokens that end a dialog
    stop_text: tuple = () # text whose appearance ends a generated reply (serving)


TEMPLATES = {
    "v1": Template("v1", {"system": "System: ", "user": "User: ", "assistant": "Assistant: "},
                   {"system": "\n", "user": "\n", "assistant": "\n"}, (specials.ENDOFTEXT,), ("\nUser:",)),
    "v2": Template("v2", {"system": "### System:\n", "user": "### User:\n", "assistant": "### Assistant:\n"},
                   {"system": "\n\n", "user": "\n\n", "assistant": "\n\n"}, (specials.ENDOFTEXT,),
                   ("\n\n### User",)),
}
DEFAULT = "v2"


def get(name: str) -> Template:
    try:
        return TEMPLATES[name]
    except KeyError:
        raise ValueError(f"unknown chat template {name!r} (known: {', '.join(sorted(TEMPLATES))})") from None


_MARKERS: dict[tuple[str, str], list[int]] = {}


def marker(tok, text: str) -> list[int]:
    """A text marker's ids (cached per tokenizer version)."""
    if not text:
        return []
    key = (tok.name, text)
    if key not in _MARKERS:
        _MARKERS[key] = tok.encode_ordinary(text)
    return list(_MARKERS[key])


def end_ids(template: Template) -> list[int]:
    return [specials.id(name) for name in template.end]


def render(turns: list[tuple[str, list[int]]], turn_masks: list[list[int]], template: str | Template, tok
           ) -> tuple[list[int], list[int]]:
    """``turns``: (role, token ids of the text); ``turn_masks``: the set's label mask per turn.
    Returns (ids, labels) with labels 1 where the token is a training target."""
    t = get(template) if isinstance(template, str) else template
    ids: list[int] = []
    labels: list[int] = []
    last_trained = False
    for (role, toks), mask in zip(turns, turn_masks):
        pre = marker(tok, t.prefix.get(role, ""))
        suf = marker(tok, t.suffix.get(role, ""))
        target = role == "assistant"
        whole = target and len(mask) > 0 and all(mask)
        ids += pre
        labels += [0] * len(pre)
        ids += list(toks)
        labels += [int(m) if target else 0 for m in mask]
        ids += suf
        labels += [1 if whole else 0] * len(suf)
        last_trained = whole
    end = end_ids(t)
    ids += end
    labels += [1 if last_trained else 0] * len(end)
    return ids, labels


def prompt(turns: list[tuple[str, list[int]]], template: str | Template, tok) -> list[int]:
    """A prompt for generation: the turns, then the assistant's prefix."""
    t = get(template) if isinstance(template, str) else template
    ids: list[int] = []
    for role, toks in turns:
        ids += marker(tok, t.prefix.get(role, "")) + list(toks) + marker(tok, t.suffix.get(role, ""))
    return ids + marker(tok, t.prefix["assistant"])
