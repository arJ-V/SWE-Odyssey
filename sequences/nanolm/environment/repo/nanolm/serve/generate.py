"""Generation for the serving slots (``bin/nl-serve``): greedy or sampled, one prompt at a time."""

from __future__ import annotations

import torch

from nanolm import runtime
from nanolm.eval.suite import load_model
from nanolm.sft import render
from nanolm.tok import specials


def stop_ids(template: str) -> set[int]:
    """Token ids that end a reply. The end of text always does."""
    return {specials.id(specials.ENDOFTEXT)}


def generate(model, prompt_ids: list[int], *, max_new: int = 64, stops: set[int] | None = None,
             temperature: float = 0.0, seed: int = 0) -> list[int]:
    runtime.init(seed)
    block = model.cfg.block_size
    ids = list(prompt_ids)
    out: list[int] = []
    g = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for _ in range(max_new):
            x = torch.tensor([ids[-block:]])
            logits, _ = model(x)
            last = logits[0, -1]
            if temperature > 0:
                nxt = int(torch.multinomial(torch.softmax(last / temperature, -1), 1, generator=g))
            else:
                nxt = int(torch.argmax(last))
            out.append(nxt)
            ids.append(nxt)
            if stops and nxt in stops:
                break
    return out


def reply(checkpoint: str, template: str, tok, user_text: str, *, max_new: int = 64, model=None) -> list[int]:
    model = model or load_model(checkpoint)
    prompt = render.prompt([("user", tok.encode_ordinary(user_text))], template, tok)
    return generate(model, prompt, max_new=max_new, stops=stop_ids(template))
