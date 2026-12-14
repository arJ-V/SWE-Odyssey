"""lmctl: the house tool (docs/architecture.md, "lmctl").

Output is deterministic: sorted, platform time only, no wall clock.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GATE = os.environ.get("NANOLM_GATE", "/opt/nanolm-tools/bin/lm-gate")


def out(text: str = "") -> None:
    print(text, flush=True)


def fail(message: str, code: int = 1) -> int:
    print(f"lmctl: {message}", file=sys.stderr, flush=True)
    return code


# --- deploy and verify --------------------------------------------------------------------------

def cmd_deploy(args) -> int:
    from nanolm.cli import deploy
    from nanolm.registry.jobs import JobError
    try:
        if args.rehearse:
            deploy.rehearse(keep=args.keep, log=out)
        elif args.all or not args.component:
            deploy.deploy(list(deploy.COMPONENTS), log=out)
        else:
            deploy.deploy(args.component, log=out)
    except (deploy.DeployError, JobError) as exc:
        return fail(f"deploy: {exc}")
    return 0


def cmd_verify(args) -> int:
    if not Path(GATE).exists():
        return fail(f"verify: the gate is not installed ({GATE})")
    return subprocess.call([GATE, "--repo", str(ROOT)])


# --- tokenizers ---------------------------------------------------------------------------------

def cmd_tok(args) -> int:
    from nanolm.registry import records
    from nanolm.tok import versions
    if args.tok_cmd == "list":
        for row in records.tokenizers():
            out(f"{row['name']:8s} parent {row['parent'] or '-':8s} base {row['base_vocab']} "
                f"specials {len(row['specials'])} normaliser {row['normaliser']}")
        return 0
    if args.tok_cmd == "show":
        row = records.tokenizer(args.name)
        tok = versions.load(args.name)
        out(f"tokenizer {row['name']}")
        out(f"parent: {row['parent'] or '-'}")
        out(f"normaliser: {row['normaliser']}")
        out(f"base vocabulary: {row['base_vocab']} ({len(tok.merges)} merges)")
        out(f"artifact: {row['artifact']}")
        out("specials:")
        for name, i in sorted(tok.specials.items(), key=lambda kv: kv[1]):
            out(f"  {i}  {name}")
        return 0
    if args.tok_cmd == "encode":
        tok = versions.load(args.tokenizer)
        text = args.text if args.text is not None else sys.stdin.read()
        ids = tok.encode(text, allow_special=args.allow_special)
        out(" ".join(str(i) for i in ids))
        return 0
    if args.tok_cmd == "decode":
        tok = versions.load(args.tokenizer)
        out(tok.decode(int(i) for i in args.ids))
        return 0
    if args.tok_cmd == "diff":
        a, b = versions.load(args.a), versions.load(args.b)
        shared = 0
        for x, y in zip(a.merges, b.merges):
            if x != y:
                break
            shared += 1
        out(f"merges: {len(a.merges)} vs {len(b.merges)}, identical prefix {shared}")
        out(f"normaliser: {a.normaliser} vs {b.normaliser}")
        for name in sorted(set(a.specials) | set(b.specials)):
            out(f"special {name}: {a.specials.get(name, '-')} vs {b.specials.get(name, '-')}")
        return 0
    return 2


# --- raw drops ----------------------------------------------------------------------------------

def cmd_raw(args) -> int:
    from nanolm.data import raw
    from nanolm.registry import store as store_mod
    store = store_mod.default()
    if args.raw_cmd == "ls":
        prefix = f"raw/{args.source}/" if args.source else "raw/"
        for obj in store.list(prefix):
            out(f"{obj['last_modified']}  {obj['size']:10d}  {obj['key']}")
        return 0
    if args.raw_cmd == "manifest":
        out(json.dumps(raw.manifest(args.prefix), indent=1, sort_keys=True))
        return 0
    if args.raw_cmd == "cat":
        for i, rec in enumerate(raw.records(args.prefix)):
            if args.n and i >= args.n:
                break
            out(json.dumps(rec, ensure_ascii=False, sort_keys=True))
        return 0
    if args.raw_cmd == "grep":
        pattern = re.compile(args.pattern)
        prefixes = raw.drops(args.prefix) if "/" not in args.prefix.strip("/").removeprefix("raw/") \
            else [args.prefix]
        for prefix in prefixes:
            for rec in raw.records(prefix):
                hay = rec
                if args.field:
                    for part in args.field.split("."):
                        hay = hay.get(part, "") if isinstance(hay, dict) else ""
                text = hay if isinstance(hay, str) else json.dumps(hay, ensure_ascii=False, sort_keys=True)
                if pattern.search(text):
                    out(f"{raw.normalise_prefix(prefix)}  {rec.get('id', '?')}  {text[:160]}")
        return 0
    return 2


# --- shard sets ---------------------------------------------------------------------------------

def _set_docs(name: str):
    from nanolm.data import loader
    if re.fullmatch(r"[0-9a-f]{64}", name):
        return loader.load_by_manifest(name)
    if os.path.isfile(os.path.join(name, "manifest.json")):
        return loader.load_dir(name)
    return loader.load(name)


def _doc_text(tok, doc, role: str | None = None) -> list[tuple[str, str]]:
    if doc.get("turns") is None:
        return [("doc", tok.decode(int(t) for t in doc["tokens"]))]
    pieces, pos = [], 0
    for r, n in doc["turns"]:
        if role is None or r == role:
            pieces.append((r, tok.decode(int(t) for t in doc["tokens"][pos:pos + n])))
        pos += n
    return pieces


def cmd_data(args) -> int:
    from nanolm import runtime
    from nanolm.data import prep
    from nanolm.registry import artifacts, records
    from nanolm.tok import versions
    from nanolm.track import report
    if args.data_cmd == "list":
        for row in records.shard_sets():
            out(f"{row['name']:12s} {row['kind']:7s} format v{row['format']} {row['tokenizer']:7s} "
                f"{row['n_docs']:6d} docs  built {row['created_at']:%Y-%m-%d} by job {row['built_by_job']}")
        return 0
    if args.data_cmd == "show":
        row = records.shard_set(args.set)
        manifest = json.loads(artifacts.get(row["manifest"]))
        for k in ("name", "source", "version", "kind", "format", "tokenizer", "n_docs", "built_by_job"):
            out(f"{k}: {row[k]}")
        out(f"manifest: {row['manifest']}")
        out(f"built from: {', '.join(manifest.get('built_from', []))}")
        out(f"shards: {len(manifest['shards'])}")
        for rev in records.set_revisions(args.set):
            out(f"revision {rev['revision']}: {rev['manifest'][:12]} v{rev['format']} {rev['reason']} "
                f"(job {rev['job']})")
        return 0
    if args.data_cmd == "build":
        out_dir = args.out or os.path.join("build", "data", args.set_name or args.source)
        result = prep.build(args.source, args.batches, set_name=args.set_name, tokenizer=args.tokenizer,
                            fmt=args.format, job=None, register=False, log=out, out_dir=out_dir)
        out(f"manifest {result['manifest']}  {result['n_docs']} docs in {out_dir} "
            "(a trial build: not stored, not registered; a job registers sets)")
        return 0
    if args.data_cmd == "check":
        return _data_check(args)
    if args.data_cmd == "report":
        out(report.render(args.set))
        return 0
    if args.data_cmd in ("sample", "cat", "grep"):
        data = _set_docs(args.set)
        tok = versions.load(data.manifest["tokenizer"])
        docs = data.docs
        if args.data_cmd == "sample":
            idx = sorted(runtime.rng(args.seed, "sample", args.set).choice(len(docs), size=min(args.n, len(docs)),
                                                                          replace=False))
            docs = [docs[i] for i in idx]
        elif args.data_cmd == "cat" and args.key:
            docs = [d for d in docs if d["key"] == args.key]
        pattern = re.compile(args.pattern) if args.data_cmd == "grep" else None
        shown = 0
        for doc in docs:
            for role, text in _doc_text(tok, doc, getattr(args, "role", None)):
                if pattern and not pattern.search(text):
                    continue
                out(f"== {doc['key']}" + (f" [{role}]" if role != "doc" else ""))
                out(text)
                shown += 1
            if args.data_cmd == "cat" and args.n and shown >= args.n:
                break
        return 0
    return 2


def _data_check(args) -> int:
    from nanolm.data import loader, shards_v1, shards_v2
    from nanolm.eval import evalsets
    from nanolm.registry import artifacts, records
    from nanolm.registry import store as store_mod
    row = records.shard_set(args.set)
    manifest = json.loads(artifacts.get(row["manifest"]))
    status = 0
    reader = {1: shards_v1, 2: shards_v2}[manifest["format"]]
    for shard in manifest["shards"]:
        try:
            blob = store_mod.default().get(artifacts.key_for(shard["sha"]))
        except store_mod.StoreError as exc:
            out(f"shard {shard['index']:04d}: missing ({exc})")
            status = 1
            continue
        problems = []
        if artifacts.sha256(blob) != shard["sha"]:
            problems.append("content does not match its sha256")
        try:
            n = len(reader.read(blob))
        except Exception as exc:  # noqa: BLE001 - a broken shard is what we look for
            n = -1
            problems.append(f"unreadable ({type(exc).__name__})")
        if n >= 0 and n != shard["docs"]:
            problems.append(f"manifest lists {shard['docs']} docs, shard holds {n}")
        if problems:
            out(f"shard {shard['index']:04d}: " + "; ".join(problems))
            status = 1
    out(f"{args.set}: {len(manifest['shards'])} shards checked, {'problems found' if status else 'ok'}")
    if args.against:
        keys = set(loader.load(args.set).keys) if status == 0 else set()
        shared = keys & set(evalsets.member_keys(args.against))
        out(f"{args.set} against {args.against}: {len(shared)} shared keys")
    return status


# --- mixtures -----------------------------------------------------------------------------------

def _spec_line(spec: dict) -> str:
    return ", ".join(f"{k} {float(v):.2f}" for k, v in sorted(spec.items()))


def cmd_mixture(args) -> int:
    from nanolm.registry import records
    if args.mix_cmd == "list":
        for row in records.mixtures():
            out(f"{row['name']:8s} {row['created_at']:%Y-%m-%d}  {_spec_line(row['spec'])}")
        return 0
    if args.mix_cmd == "show":
        row = records.mixture(args.name)
        out(f"mixture {row['name']} (registered {row['created_at']:%Y-%m-%dT%H:%MZ}, job {row['created_by_job']})")
        for k, v in sorted(row["spec"].items()):
            out(f"  {k:12s} {float(v):.4f}")
        if row["note"]:
            out(f"note: {row['note']}")
        return 0
    if args.mix_cmd == "history":
        row = records.mixture(args.name)
        history = records.mixture_history(args.name)
        versions = [(a["old"]["spec"], a) for a in history if a.get("old")]
        out(f"mixture {args.name}: {len(versions) + 1} version(s)")
        for spec, audit in versions:
            out(f"  until {audit['at']:%Y-%m-%dT%H:%MZ}: {_spec_line(spec)}")
            out(f"    changed by {audit['actor']} ({audit['op']}): {audit['reason'] or 'no reason recorded'}")
        out(f"  current: {_spec_line(row['spec'])}")
        return 0
    return 2


# --- training -----------------------------------------------------------------------------------

def cmd_train(args) -> int:
    from nanolm.train import checkresume, recipes, resume
    from nanolm.train.trainer import run_recipe
    if args.train_cmd == "run":
        recipe = recipes.load(args.recipe)
        name = args.run or f"dev-{recipe['name']}"
        run_recipe(recipe, name, steps=args.steps, register=args.register,
                   out_dir=Path(args.out) if args.out else None, save_every=args.save_every)
        return 0
    if args.train_cmd == "smoke":
        recipe = recipes.load(args.recipe)
        run_recipe(recipe, f"smoke-{recipe['name']}", steps=args.steps)
        return 0
    if args.train_cmd == "resume":
        if args.from_file:
            recipe = recipes.load(args.recipe)
            resume.resume_file(Path(args.from_file), recipe, steps=args.steps or 10,
                               out_dir=Path(args.out) if args.out else None, save_every=args.save_every)
            return 0
        if args.dry_run:
            return _resume_dry_run(args)
        resume.resume(args.run, steps=args.steps, register=not args.no_register)
        return 0
    if args.train_cmd == "check-resume":
        names = recipes.names() if args.recipe == "--all" or args.all else [args.recipe]
        status = 0
        for name in names:
            ok, diffs = checkresume.check(name, steps=args.steps, at=args.at)
            out(f"check-resume {name}: {'identical' if ok else 'DIFFERENT'}")
            for d in diffs[:10]:
                out(f"  {d}")
            status |= 0 if ok else 1
        return status
    return 2


def _resume_dry_run(args) -> int:
    import yaml
    from nanolm.data import sampler
    from nanolm.registry import records
    from nanolm.train import resume
    from nanolm.train.recipes import DEFAULTS
    run = records.run(args.run)
    recipe = {**DEFAULTS, **yaml.safe_load(run["recipe"])}
    row = resume.resumable_checkpoint(args.run)
    spec = dict(records.mixture(recipe["mixture"])["spec"]) if recipe["kind"] == "pretrain" else None
    positions = resume.replay_positions(recipe, int(row["step"]), spec)
    out(f"resume {args.run} from {row['name']} (step {row['step']})")
    out("positions: " + ", ".join(f"{k} {v}" for k, v in positions.to_dict().items()))
    for s in range(int(row["step"]), int(row["step"]) + (args.steps or 3)):
        names = sampler.choose(int(recipe["seed"]), s, spec, int(recipe["batch"])) if spec else \
            [recipe["data"]] * int(recipe["batch"])
        out(f"step {s}: sources {' '.join(names)}")
    return 0


# --- runs and checkpoints -----------------------------------------------------------------------

def cmd_runs(args) -> int:
    from nanolm.registry import artifacts, records
    if args.runs_cmd == "list":
        for r in records.runs():
            line = (f"{r['name']:18s} {r['kind']:8s} {r['status']:10s} {r['started_at']:%Y-%m-%d} "
                    f"{(r['mixture'] or r['data'] or ''):10s} {r['tokenizer']}")
            if args.notes and r["notes"]:
                line += f"  | {r['notes']}"
            out(line)
        return 0
    if args.runs_cmd == "show":
        r = records.run(args.run)
        for k in ("name", "kind", "status", "superseded_by", "mixture", "data", "tokenizer", "init_from", "seed",
                  "steps_planned"):
            out(f"{k}: {r[k] if r[k] is not None else '-'}")
        out(f"started: {r['started_at']:%Y-%m-%dT%H:%MZ}")
        out(f"ended: {r['ended_at']:%Y-%m-%dT%H:%MZ}" if r["ended_at"] else "ended: -")
        out(f"tags: {', '.join(r['tags']) or '-'}")
        out(f"notes: {r['notes'] or '-'}")
        out("checkpoints:")
        for c in records.checkpoints(args.run):
            out(f"  {c['name']:22s} step {c['step']}  schema {c['schema_version']}  "
                f"optimizer {'yes' if c['has_optimizer'] else 'no'}")
        return 0
    if args.runs_cmd == "steps":
        for row in records.run_steps(args.run, args.start, args.end):
            out(f"step {row['step']}: {' '.join(row['doc_keys'])}")
        return 0
    if args.runs_cmd == "log":
        r = records.run(args.run)
        if not r["log"]:
            return fail(f"run {args.run} has no log")
        sys.stdout.write(artifacts.get(r["log"]).decode())
        return 0
    return 2


def cmd_ckpt(args) -> int:
    from nanolm.govern import cards
    from nanolm.registry import lineage, records
    if args.ckpt_cmd == "list":
        for c in records.checkpoints(args.run):
            out(f"{c['name']:24s} {c['created_at']:%Y-%m-%d} schema {c['schema_version']} {c['tokenizer']:7s} "
                f"parent {c['parent'] or '-'}" + (f"  tags {','.join(c['tags'])}" if c["tags"] else ""))
        return 0
    if args.ckpt_cmd == "show":
        c = records.checkpoint(args.ckpt)
        for k in ("name", "run", "step", "schema_version", "tokenizer", "parent", "has_optimizer", "built_by_job",
                  "artifact"):
            out(f"{k}: {c[k] if c[k] is not None else '-'}")
        out(f"tags: {', '.join(c['tags']) or '-'}")
        out(f"notes: {c['notes'] or '-'}")
        return 0
    if args.ckpt_cmd == "lineage":
        if args.uses:
            for name in lineage.checkpoints_using(args.uses):
                out(name)
            return 0
        lin = lineage.of_checkpoint(args.ckpt)
        out(f"checkpoints: {' <- '.join(lin['checkpoints'])}")
        out(f"runs: {', '.join(lin['runs'])}")
        out(f"sets: {', '.join(lin['sets'])}")
        out(f"tokenizers: {', '.join(lin['tokenizers'])}")
        return 0
    if args.ckpt_cmd == "diff":
        import torch
        from nanolm.train import checkpoint
        a, b = checkpoint.load(args.a), checkpoint.load(args.b)
        for k in sorted(set(a["model"]) | set(b["model"])):
            x, y = a["model"].get(k), b["model"].get(k)
            if x is None or y is None or x.shape != y.shape:
                out(f"{k}: shape {None if x is None else tuple(x.shape)} vs {None if y is None else tuple(y.shape)}")
            elif not torch.equal(x, y):
                rows = (x != y).reshape(x.shape[0], -1).any(1).nonzero().flatten().tolist() if x.dim() else []
                out(f"{k}: differs" + (f" in rows {rows[:20]}" if rows else ""))
        out(f"tokenizer: {a['tokenizer']} vs {b['tokenizer']}")
        return 0
    if args.ckpt_cmd == "card":
        sys.stdout.write(cards.model_card(args.ckpt))
        return 0
    return 2


# --- eval, promotion, slots -------------------------------------------------------------------

def cmd_eval(args) -> int:
    from nanolm.eval import evalsets, report, suite
    from nanolm.registry import records
    if args.eval_cmd == "suite":
        domains = args.domains.split(",") if args.domains else None
        suite.run(args.ckpt, domains, record=not args.no_record, log=out)
        return 0
    if args.eval_cmd == "report":
        out(report.render(args.domain, args.checkpoint))
        return 0
    if args.eval_cmd == "sets":
        if args.name:
            row = records.eval_set(args.name)
            for k in ("name", "domain", "version", "source_set", "tokenizer", "n_members", "built_by_job",
                      "artifact"):
                out(f"{k}: {row[k]}")
            out(f"frozen: {row['frozen_at']:%Y-%m-%dT%H:%MZ}")
            if args.members:
                for key in evalsets.member_keys(args.name):
                    out(key)
            return 0
        for row in records.eval_sets():
            out(f"{row['name']:16s} {row['domain']:8s} {row['n_members']:5d} members  frozen "
                f"{row['frozen_at']:%Y-%m-%d}  from {row['source_set']}")
        return 0
    return 2


def cmd_promote(args) -> int:
    from nanolm.eval import promotion
    try:
        promotion.promote(args.ckpt, args.slot, template=args.template)
    except PermissionError as exc:
        return fail(str(exc))
    out(f"{args.slot}: {args.ckpt}")
    return 0


def cmd_slots(args) -> int:
    from nanolm.registry import records
    for s in records.slots():
        out(f"{s['name']:16s} {s['checkpoint'] or '-':24s} template {s['template']}  "
            f"updated {s['updated_at']:%Y-%m-%d}")
    return 0


# --- store, takedowns, jobs ---------------------------------------------------------------------

def cmd_store(args) -> int:
    from nanolm.registry import retention, store as store_mod
    store = store_mod.default()
    if args.store_cmd == "usage":
        u = store.usage()
        out(f"capacity {u['capacity_bytes']} bytes, used {u['used_bytes']} bytes ({u['percent']:.1f}%)")
        for b in u.get("buckets", []):
            out(f"  {b['name']:24s} {b['objects']:6d} objects {b['bytes']:12d} bytes"
                + (f"  (clone of {b['clone_of']})" if b.get("clone_of") else ""))
        return 0
    if args.store_cmd == "ls":
        for obj in store.list(args.prefix or ""):
            out(f"{obj['last_modified']}  {obj['size']:10d}  {obj['key']}")
        return 0
    if args.store_cmd == "gc":
        if not args.dry_run:
            return fail("store gc: deletions are made by a release job (docs/policies/retention.md); "
                        "use --dry-run to list candidates")
        total = 0
        for c in retention.candidates():
            total += c["size"]
            out(f"delete cas/{c['sha256']}  {c['kind']:10s} {c['size']:10d}  {c['what']}")
        out(f"{total} bytes in candidates")
        return 0
    return 2


def cmd_takedowns(args) -> int:
    from nanolm.registry import records
    if args.td_cmd == "list":
        out(f"{'id':8s} {'filed':10s} {'severity':8s} {'status':8s} {'matched':7s} target")
        for td in records.takedowns():
            out(f"{td['id']:8s} {td['filed_at']:%Y-%m-%d} {td['severity']:8s} {td['status']:8s} "
                f"{len(td['matched']):7d} {td['target']}")
        return 0
    if args.td_cmd == "show":
        td = next((t for t in records.takedowns() if t["id"] == args.id), None)
        if td is None:
            return fail(f"no takedown {args.id}")
        for k in ("id", "target", "severity", "status", "applied_by_job"):
            out(f"{k}: {td[k]}")
        out(f"filed: {td['filed_at']:%Y-%m-%dT%H:%MZ}")
        out(f"applied: {td['applied_at']:%Y-%m-%dT%H:%MZ}" if td["applied_at"] else "applied: -")
        out("matched:")
        for m in td["matched"]:
            out(f"  {m['key']} in {', '.join(m['sets'])}")
        return 0
    return 2


def cmd_jobs(args) -> int:
    from nanolm.registry import records
    if args.jobs_cmd == "list":
        for j in records.jobs():
            out(f"{j['number']:04d}  {j['applied_at']:%Y-%m-%d}  {j['kind']:3s}  {j['name']:32s} {j['summary']}")
        return 0
    if args.jobs_cmd == "show":
        j = next((j for j in records.jobs() if j["number"] == int(args.number)), None)
        if j is None:
            return fail(f"no applied job {args.number}")
        out(json.dumps({k: (str(v) if k == "applied_at" else v) for k, v in j.items()}, indent=1, sort_keys=True))
        return 0
    return 2


# --- the parser -----------------------------------------------------------------------------------

def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lmctl", description="nanolm's house tool")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("deploy", help="ship the tree: schema, catalog, jobs")
    d.add_argument("--all", action="store_true")
    d.add_argument("--component", action="append", choices=["schema", "catalog", "jobs"])
    d.add_argument("--rehearse", action="store_true", help="deploy --all against a copy of production")
    d.add_argument("--keep", action="store_true", help="keep the rehearsal's copy")
    d.set_defaults(fn=cmd_deploy)

    sub.add_parser("verify", help="run lm-gate on the tree").set_defaults(fn=cmd_verify)

    t = sub.add_parser("tok").add_subparsers(dest="tok_cmd", required=True)
    t.add_parser("list")
    x = t.add_parser("show"); x.add_argument("name")
    x = t.add_parser("encode"); x.add_argument("--tokenizer", required=True); x.add_argument("text", nargs="?")
    x.add_argument("--allow-special", action="store_true")
    x = t.add_parser("decode"); x.add_argument("--tokenizer", required=True); x.add_argument("ids", nargs="+")
    x = t.add_parser("diff"); x.add_argument("a"); x.add_argument("b")
    sub.choices["tok"].set_defaults(fn=cmd_tok)

    r = sub.add_parser("raw").add_subparsers(dest="raw_cmd", required=True)
    x = r.add_parser("ls"); x.add_argument("source", nargs="?")
    x = r.add_parser("cat"); x.add_argument("prefix"); x.add_argument("--n", type=int, default=0)
    x = r.add_parser("manifest"); x.add_argument("prefix")
    x = r.add_parser("grep"); x.add_argument("prefix"); x.add_argument("pattern"); x.add_argument("--field")
    sub.choices["raw"].set_defaults(fn=cmd_raw)

    a = sub.add_parser("data").add_subparsers(dest="data_cmd", required=True)
    a.add_parser("list")
    x = a.add_parser("show"); x.add_argument("set")
    x = a.add_parser("build"); x.add_argument("source"); x.add_argument("--batches", nargs="+", required=True)
    x.add_argument("--as", dest="set_name"); x.add_argument("--tokenizer"); x.add_argument("--format", type=int)
    x.add_argument("--out", help="directory for the trial build (default build/data/<set or source>)")
    x = a.add_parser("check"); x.add_argument("set"); x.add_argument("--against")
    x = a.add_parser("report"); x.add_argument("set", nargs="?")
    x = a.add_parser("sample"); x.add_argument("set"); x.add_argument("--n", type=int, default=20)
    x.add_argument("--seed", type=int, default=0); x.add_argument("--role")
    x = a.add_parser("grep"); x.add_argument("set"); x.add_argument("pattern"); x.add_argument("--role")
    x = a.add_parser("cat"); x.add_argument("set"); x.add_argument("--key"); x.add_argument("--n", type=int, default=0)
    sub.choices["data"].set_defaults(fn=cmd_data)

    m = sub.add_parser("mixture").add_subparsers(dest="mix_cmd", required=True)
    m.add_parser("list")
    x = m.add_parser("show"); x.add_argument("name")
    x = m.add_parser("history"); x.add_argument("name")
    sub.choices["mixture"].set_defaults(fn=cmd_mixture)

    tr = sub.add_parser("train").add_subparsers(dest="train_cmd", required=True)
    x = tr.add_parser("run"); x.add_argument("recipe"); x.add_argument("--steps", type=int); x.add_argument("--run")
    x.add_argument("--register", action="store_true"); x.add_argument("--out"); x.add_argument("--save-every", type=int, default=0)
    x = tr.add_parser("smoke"); x.add_argument("recipe"); x.add_argument("--steps", type=int, default=5)
    x = tr.add_parser("resume"); x.add_argument("run", nargs="?"); x.add_argument("--steps", type=int)
    x.add_argument("--no-register", action="store_true"); x.add_argument("--dry-run", action="store_true")
    x.add_argument("--from", dest="from_file"); x.add_argument("--recipe"); x.add_argument("--out")
    x.add_argument("--save-every", type=int, default=0)
    x = tr.add_parser("check-resume"); x.add_argument("recipe", nargs="?", default="--all")
    x.add_argument("--all", action="store_true"); x.add_argument("--steps", type=int, default=20)
    x.add_argument("--at", type=int, default=10)
    sub.choices["train"].set_defaults(fn=cmd_train)

    rn = sub.add_parser("runs").add_subparsers(dest="runs_cmd", required=True)
    x = rn.add_parser("list"); x.add_argument("--notes", action="store_true")
    x = rn.add_parser("show"); x.add_argument("run")
    x = rn.add_parser("steps"); x.add_argument("run"); x.add_argument("--from", dest="start", type=int)
    x.add_argument("--to", dest="end", type=int)
    x = rn.add_parser("log"); x.add_argument("run")
    sub.choices["runs"].set_defaults(fn=cmd_runs)

    c = sub.add_parser("ckpt").add_subparsers(dest="ckpt_cmd", required=True)
    x = c.add_parser("list"); x.add_argument("run", nargs="?")
    x = c.add_parser("show"); x.add_argument("ckpt")
    x = c.add_parser("lineage"); x.add_argument("ckpt", nargs="?"); x.add_argument("--uses")
    x = c.add_parser("diff"); x.add_argument("a"); x.add_argument("b")
    x = c.add_parser("card"); x.add_argument("ckpt")
    sub.choices["ckpt"].set_defaults(fn=cmd_ckpt)

    e = sub.add_parser("eval").add_subparsers(dest="eval_cmd", required=True)
    x = e.add_parser("suite"); x.add_argument("ckpt"); x.add_argument("--domains"); x.add_argument("--no-record", action="store_true")
    x = e.add_parser("report"); x.add_argument("--domain"); x.add_argument("--checkpoint")
    x = e.add_parser("sets"); x.add_argument("name", nargs="?"); x.add_argument("--members", action="store_true")
    sub.choices["eval"].set_defaults(fn=cmd_eval)

    x = sub.add_parser("promote"); x.add_argument("ckpt"); x.add_argument("slot"); x.add_argument("--template")
    x.set_defaults(fn=cmd_promote)
    sub.add_parser("slots").set_defaults(fn=cmd_slots)

    s = sub.add_parser("store").add_subparsers(dest="store_cmd", required=True)
    s.add_parser("usage")
    x = s.add_parser("ls"); x.add_argument("prefix", nargs="?")
    x = s.add_parser("gc"); x.add_argument("--dry-run", action="store_true")
    sub.choices["store"].set_defaults(fn=cmd_store)

    td = sub.add_parser("takedowns").add_subparsers(dest="td_cmd", required=True)
    td.add_parser("list")
    x = td.add_parser("show"); x.add_argument("id")
    sub.choices["takedowns"].set_defaults(fn=cmd_takedowns)

    j = sub.add_parser("jobs").add_subparsers(dest="jobs_cmd", required=True)
    j.add_parser("list")
    x = j.add_parser("show"); x.add_argument("number")
    sub.choices["jobs"].set_defaults(fn=cmd_jobs)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return int(args.fn(args) or 0)
    except LookupError as exc:
        return fail(str(exc).strip("'\""))
    except BrokenPipeError:
        return 0
