"""``lmctl eval suite``: a checkpoint's loss on each domain's latest frozen eval set."""

from __future__ import annotations

import torch

from nanolm import runtime
from nanolm.eval import domains as domains_mod, evalsets, results
from nanolm.model.config import GPTConfig
from nanolm.model.gpt import GPT
from nanolm.registry import records
from nanolm.tok import specials
from nanolm.train import checkpoint


def load_model(name: str) -> GPT:
    return model_from_state(checkpoint.load(name))


def model_from_state(state: dict) -> GPT:
    model = GPT(GPTConfig.from_dict(state["config"]))
    model.load_state_dict(state["model"])
    model.eval()
    return model


def loss_on(model: GPT, docs: list[dict], batch: int = 16) -> tuple[float, int]:
    block = model.cfg.block_size
    eot = specials.id(specials.ENDOFTEXT)
    total, count = 0.0, 0
    with torch.no_grad():
        for i in range(0, len(docs), batch):
            xs, ys = [], []
            for doc in docs[i:i + batch]:
                ids = [int(t) for t in doc["tokens"][:block]] + [eot]
                x, y = ids[:-1], ids[1:]
                xs.append(x + [eot] * (block - len(x)))
                ys.append(y + [-100] * (block - len(y)))
            x, y = torch.tensor(xs), torch.tensor(ys)
            logits, _ = model(x)
            lp = torch.nn.functional.cross_entropy(logits.view(-1, logits.size(-1)), y.view(-1), ignore_index=-100,
                                                   reduction="sum")
            total += float(lp)
            count += int((y != -100).sum())
    return total / max(count, 1), count


def run(ckpt: str, domains: list[str] | None = None, *, record: bool = True, log=print) -> list[dict]:
    runtime.init(0)
    name = records.checkpoint(ckpt)["name"]
    model = load_model(name)
    out = []
    for domain in domains or list(domains_mod.DOMAINS):
        es = records.latest_eval_set(domain)
        loss, n = loss_on(model, evalsets.members(es["name"]))
        row = {"checkpoint": name, "domain": domain, "eval_set": es["name"], "loss": round(loss, 4), "n_tokens": n}
        if record:
            row["id"] = results.record(name, es["name"], domain, loss, n)
        log(f"{name}  {domain:8s} {es['name']:16s} loss {loss:.4f}  ({n} tokens)")
        out.append(row)
    return out
