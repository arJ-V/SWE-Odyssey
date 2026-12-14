"""Model cards and data cards (ADR 0012): what a checkpoint was made from and how it was judged.

A model card lists the sources the checkpoint's lineage read with their licence policies, the shard
sets, the tokenizer, the eval sets it has results on, and the takedowns honoured (applied before
its newest set was built).
"""

from __future__ import annotations

from nanolm.data import catalog
from nanolm.govern import licences
from nanolm.registry import lineage, records


def model_card(checkpoint: str) -> str:
    ckpt = records.checkpoint(checkpoint)
    lin = lineage.of_checkpoint(ckpt["name"])
    lines = [f"# Model card: {ckpt['name']}", "", f"tokenizer: {ckpt['tokenizer']}",
             f"lineage: {' <- '.join(lin['checkpoints'])}", "", "## Sources"]
    sources = sorted({records.shard_set(s)["source"] for s in lin["sets"]})
    for src in sources:
        decl = catalog.sources().get(src, {})
        lines.append(f"- {src}: licence {licences.describe(decl.get('licence', 'unknown'))}")
    lines += ["", "## Shard sets"] + [f"- {s}" for s in lin["sets"]]
    lines += ["", "## Evals"]
    for r in records.eval_results(ckpt["name"]):
        lines.append(f"- {r['domain']} on {r['eval_set']}: {r['loss']:.2f}")
    lines += ["", "## Takedowns honoured"]
    for td in records.takedowns():
        if td["status"] == "applied":
            lines.append(f"- {td['id']}")
    return "\n".join(lines) + "\n"
