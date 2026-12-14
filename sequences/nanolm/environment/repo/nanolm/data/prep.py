"""Prep: raw drops to a shard set (ADR 0004; runbook docs/runbooks/rebuild-a-source.md).

Stages, in this order (the gate's H3-stage-order checks it)::

    adapt        raw records -> documents with their keys (the source's adapter)
    normalise    document text (nanolm.data.normalise)
    licence      documents the source's licence policy does not allow are dropped
    dedupe_exact repeated normalised text, first key kept
    split        blake2b(salt, key): eval-split documents never enter a train set
    dedupe_near  near-duplicates inside the train split, when the source declares it
    exclude_eval documents that are members of a frozen eval set of the same domain
    takedowns    documents an applied takedown names
    tokenize     text to ids; dialogs also get their label masks (nanolm.sft.masks)

The result is a manifest and its shards, written as artifacts; a set is registered only by a job.
"""

from __future__ import annotations

import json
from typing import Iterable

from nanolm.data import catalog, dedupe, normalise, raw, shards_v1, shards_v2, split
from nanolm.data.document import Doc, Turn
from nanolm.govern import licences
from nanolm.registry import artifacts, db, records
from nanolm.tok import versions

STAGES = ("adapt", "normalise", "licence", "dedupe_exact", "split", "dedupe_near", "exclude_eval", "takedowns",
          "tokenize")
DEFAULT_TOKENIZER = "tok-v2"
DOCS_PER_SHARD = 256


class PrepError(RuntimeError):
    pass


def encode_text(tok, text: str) -> list[int]:
    return tok.encode(text, allow_special=True)


def adapt(source: str, batches: Iterable[str], store=None) -> list[Doc]:
    decl = catalog.source(source)
    adapter = catalog.adapter(decl["adapter"])
    docs: list[Doc] = []
    for prefix in batches:
        docs.extend(adapter.documents(raw.records(prefix, store), decl))
    return docs


def normalise_docs(docs: list[Doc]) -> list[Doc]:
    for doc in docs:
        doc.text = normalise.text(doc.text)
        if doc.turns is not None:
            doc.turns = [Turn(t.role, normalise.text(t.text)) for t in doc.turns]
    return docs


def eval_member_keys(domain: str) -> set[str]:
    """Keys of every frozen eval set of a domain (all versions)."""
    keys: set[str] = set()
    for row in records.eval_sets():
        if row["domain"] == domain:
            keys.update(d["key"] for d in shards_v2.read(artifacts.get(row["artifact"])))
    return keys


def select(source: str, docs: list[Doc], *, split_decl: dict | None = None, report: dict | None = None
           ) -> tuple[list[Doc], list[Doc]]:
    """Every stage up to and including dedupe_near: (train documents, eval-split documents)."""
    decl = catalog.source(source)
    report = report if report is not None else {}
    report["adapted"] = len(docs)
    docs = normalise_docs(docs)
    allowed = [d for d in docs if licences.allowed(decl["licence"], d)]
    report["licence_dropped"] = len(docs) - len(allowed)
    docs, dropped = dedupe.exact(allowed)
    report["exact_dropped"] = len(dropped)
    sp = split_decl or decl["split"]
    train = [d for d in docs if not split.in_eval(sp["salt"], d.key, int(sp["eval_permille"]))]
    evals = [d for d in docs if split.in_eval(sp["salt"], d.key, int(sp["eval_permille"]))]
    report["eval_split"] = len(evals)
    near = (decl.get("dedupe") or {}).get("near")
    if near:
        train, dropped = dedupe.near(train, float(near.get("jaccard", 0.8)), int(near.get("shingle", 5)))
        report["near_dropped"] = len(dropped)
    return train, evals


def tokenize(docs: list[Doc], tok) -> list[dict]:
    from nanolm.sft import masks
    out = []
    for doc in docs:
        if doc.turns is None:
            out.append({"key": doc.key, "tokens": encode_text(tok, doc.text)})
            continue
        tokens, mask, turns = [], [], []
        for turn in doc.turns:
            ids = encode_text(tok, turn.text)
            tokens.extend(ids)
            mask.extend(masks.turn_label_mask(turn.role, turn.text, len(ids)))
            turns.append((turn.role, len(ids)))
        out.append({"key": doc.key, "tokens": tokens, "mask": mask, "turns": turns})
    return out


def write_set(set_name: str, source: str, encoded: list[dict], *, tokenizer: str, fmt: int, job: int | None,
              run: str | None = None, extra: dict | None = None, out_dir=None) -> tuple[str, dict]:
    """Write shards and manifest as artifacts; returns (manifest sha, manifest). With ``out_dir``, a trial
    build: the shards (named by their sha256) and ``manifest.json`` go to that local directory instead,
    and nothing reaches the store or the registry."""
    if out_dir is not None:
        from pathlib import Path
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
    writer = {1: shards_v1, 2: shards_v2}.get(fmt)
    if writer is None:
        raise PrepError(f"unknown shard format {fmt}")
    tok_row = records.tokenizer(tokenizer)
    shards = []
    for i in range(0, max(len(encoded), 1), DOCS_PER_SHARD):
        chunk = encoded[i:i + DOCS_PER_SHARD]
        if not chunk:
            break
        blob = writer.write(chunk, tokenizer)
        if out_dir is not None:
            sha = artifacts.sha256(blob)
            (out_dir / sha).write_bytes(blob)
        else:
            sha = artifacts.put(blob, "shard", parents=[tok_row["artifact"]], built_by_job=job, built_by_run=run,
                                meta={"set": set_name, "index": len(shards)})
        shards.append({"index": len(shards), "sha": sha, "docs": len(chunk)})
    kind = "dialogs" if any(e.get("turns") is not None for e in encoded) else "docs"
    manifest = {"set": set_name, "source": source, "kind": kind, "format": fmt, "tokenizer": tokenizer,
                "shards": shards, "n_docs": len(encoded), **(extra or {})}
    blob = json.dumps(manifest, sort_keys=True, indent=1).encode()
    if out_dir is not None:
        (out_dir / "manifest.json").write_bytes(blob)
        return artifacts.sha256(blob), manifest
    sha = artifacts.put(blob, "manifest", parents=[s["sha"] for s in shards], built_by_job=job, built_by_run=run,
                        meta={"set": set_name})
    return sha, manifest


def build(source: str, batches: list[str], *, set_name: str | None = None, tokenizer: str | None = None,
          fmt: int | None = None, job: int | None = None, register: bool = False, log=print,
          out_dir=None) -> dict:
    """Build a shard set of ``source`` from raw drops. Registers it when ``register`` (jobs only); with
    ``out_dir``, a trial build into a local directory (``lmctl data build``)."""
    decl = catalog.source(source)
    tokenizer = tokenizer or DEFAULT_TOKENIZER
    fmt = int(fmt or decl["format"])
    set_name = set_name or f"{source}@{records.next_version(source)}"
    report: dict = {}
    docs = adapt(source, batches)
    train, _ = select(source, docs, report=report)
    members = eval_member_keys(source)
    kept = [d for d in train if d.key not in members]
    report["eval_excluded"] = len(train) - len(kept)
    targets = records.applied_takedown_targets()
    removed = [d.key for d in kept if d.key in targets]
    kept = [d for d in kept if d.key not in targets]
    report["takedowns_excluded"] = len(removed)
    kept.sort(key=lambda d: d.key)
    tok = versions.load(tokenizer)
    encoded = tokenize(kept, tok)
    log(f"[prep {set_name}] " + ", ".join(f"{k} {v}" for k, v in report.items()) + f", kept {len(encoded)}")
    sha, manifest = write_set(set_name, source, encoded, tokenizer=tokenizer, fmt=fmt, job=job,
                              extra={"built_from": list(batches), "split": decl["split"], "report": report,
                                     "takedowns_excluded": sorted(removed)}, out_dir=out_dir)
    if register:
        if job is None:
            raise PrepError("a shard set is registered by a job (ADR 0009)")
        records.register_set(set_name, source=source, kind=manifest["kind"], fmt=fmt, tokenizer=tokenizer,
                             manifest=sha, n_docs=len(encoded), job=job)
    return {"set": set_name, "manifest": sha, "n_docs": len(encoded), "report": report}
