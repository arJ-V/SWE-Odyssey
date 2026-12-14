"""Ops on tokenizer versions."""

from __future__ import annotations

from nanolm.data import prep
from nanolm.jobs.ops import op
from nanolm.tok import bpe, specials, versions


@op
def train_tokenizer(ctx, *, name: str, sources: dict, normaliser: str = "nfkc", parent: str | None = None) -> dict:
    """Train a BPE tokenizer on raw drops ({source: [batch, ...]}) and register it."""
    texts = []
    for source, batches in sorted(sources.items()):
        for doc in prep.normalise_docs(prep.adapt(source, batches)):
            texts.append(doc.text)
    chain = versions.ancestors(parent) if parent else []
    tok_specials = specials.lineage_specials(name, ([parent] if parent else []) + chain)
    tok = bpe.train(name, texts, base_vocab=specials.BASE_VOCAB, normaliser=normaliser, specials=tok_specials,
                    log=ctx.log)
    sha = versions.register(tok, parent=parent, job=ctx.number, sources=sorted(sources))
    return {"tokenizer": name, "artifact": sha, "merges": len(tok.merges)}
