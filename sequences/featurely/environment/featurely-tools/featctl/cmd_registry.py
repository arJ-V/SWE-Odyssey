# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""`featctl registry list | show REF [--json] | consumers [--json]` and `featctl publish REF [--amend REASON]`."""

from __future__ import annotations

import json

import yaml

from featctl import child, lock
from featctl.context import Context, ToolError, iso


def _specs(ctx: Context) -> dict:
    specs, problems = lock.read_registry(ctx.repo)
    if problems:
        raise ToolError("the registry cannot be read: " + "; ".join(f"{w}: {p}" for w, p in problems))
    return specs


def _policy(spec) -> str:
    policy = str(spec.spec.get("missing_value_policy", ""))
    return f"constant {spec.spec.get('fill_value')}" if policy == "constant" else policy


def list_(ctx: Context, args) -> int:
    specs = _specs(ctx)
    entries = lock.read_lock(ctx.repo)["versions"]
    print(f"{'REF':40} {'STATUS':11} {'MODE':10} {'VIEW':18} {'DTYPE':8} {'ONLINE':7} {'POLICY':17} LOCK")
    for ref, spec in specs.items():
        entry = entries.get(ref)
        amendments = len((entry or {}).get("amendments") or [])
        state = "-" if not entry else f"locked, {amendments} amendment(s)" if amendments else "locked"
        print(f"{ref:40} {spec.status:11} {spec.mode:10} {spec.view:18} {str(spec.spec.get('dtype')):8} "
              f"{'yes' if spec.online else 'no':7} {_policy(spec):17} {state}")
    return 0


def show(ctx: Context, args) -> int:
    specs = _specs(ctx)
    spec = specs.get(args.ref)
    if spec is None:
        raise ToolError(f"unknown feature version {args.ref!r} (`featctl registry list`)", 2)
    entry = lock.read_lock(ctx.repo)["versions"].get(args.ref)
    data = {
        "ref": spec.ref, "file": spec.path,
        "feature": {k: v for k, v in spec.feature.items() if k != "versions"},
        "version": spec.spec,
        "definition_sha256": lock.definition_hash(ctx.repo, spec),
        "lock": entry,
    }
    if args.json:
        print(json.dumps(data, indent=2, sort_keys=True, default=str))
        return 0
    print(f"{spec.ref}  ({spec.path})")
    print(yaml.safe_dump({"feature": data["feature"], "version": spec.spec}, sort_keys=False).rstrip())
    print(f"definition sha256: {data['definition_sha256']}")
    if entry:
        record = lock.latest(entry)
        print(f"lock: published {entry.get('published_at')}, sha256 {lock.short(record['sha256'])}, "
              f"{len(entry.get('amendments') or [])} amendment(s)")
        for part in sorted(record["slot"] or {}):
            print(f"  slot {part}: {lock.slot_text(record['slot'], part)}")
    else:
        print("lock: no entry (not published)")
    return 0


def consumers(ctx: Context, args) -> int:
    with open(ctx.repo / "registry" / "consumers.yaml", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    readers = data.get("consumers") or {}
    if args.json:
        print(json.dumps({"consumers": readers}, indent=2, sort_keys=True))
        return 0
    for name, spec in sorted(readers.items()):
        reads = ", ".join((spec or {}).get("reads") or []) or "nothing"
        print(f"{name:20} {str((spec or {}).get('owner', '')):14} reads {reads}")
    return 0


def publish(ctx: Context, args) -> int:
    specs = _specs(ctx)
    spec = specs.get(args.ref)
    if spec is None:
        raise ToolError(f"unknown feature version {args.ref!r} (`featctl registry list`)", 2)
    if not spec.locked:
        raise ToolError(f"{args.ref} has status {spec.status or 'none'}: set its status to published in "
                        f"{spec.path} first")
    if args.amend is not None and not args.amend.strip():
        raise ToolError("--amend needs a reason", 2)
    slot = child.probe(ctx, {"slots": {spec.ref: spec.slot_request()}})["slots"][spec.ref]
    if isinstance(slot, dict) and "error" in slot:
        raise ToolError(f"{args.ref}: the encoder gives no slot: {slot['error']}")
    record = {"sha256": lock.definition_hash(ctx.repo, spec), "slot": slot}
    data = lock.read_lock(ctx.repo)
    entry = data["versions"].get(spec.ref)
    now = iso(ctx.now())
    if args.amend is None:
        if entry:
            print(f"{spec.ref} is already published")
            return 1
        data["versions"][spec.ref] = {**record, "published_at": now, "amendments": []}
        lock.write_lock(ctx.repo, data)
        print(f"published {spec.ref}: sha256 {lock.short(record['sha256'])}")
    else:
        if not entry:
            print(f"{spec.ref} is not published yet; publish it without --amend")
            return 1
        if lock.latest(entry) == record:
            print(f"{spec.ref}: definition and slot match registry/registry.lock; nothing to amend")
            return 1
        entry.setdefault("amendments", []).append({**record, "reason": args.amend.strip(), "at": now})
        lock.write_lock(ctx.repo, data)
        print(f"amended {spec.ref}: sha256 {lock.short(record['sha256'])} ({args.amend.strip()})")
    for part in sorted(slot or {}):
        print(f"  slot {part}: {lock.slot_text(slot, part)}")
    return 0
