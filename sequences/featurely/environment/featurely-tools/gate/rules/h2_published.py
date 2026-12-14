# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H2-published (ADR 0001): every published (or deprecated) version has an entry in
registry/registry.lock, and its definition hash and its slot are those of the entry's latest record
(the entry itself, or its last amendment). Lock entries belong to versions the registry publishes,
and amendments are complete records."""

from __future__ import annotations

from pathlib import Path

import gate_rules_common as common
from featctl import lock
from gate.engine import Finding

RULE = "H2-published"


def check(repo: Path) -> list[Finding]:
    findings = []
    specs, _ = common.registry(repo)
    try:
        entries = lock.read_lock(repo)["versions"]
    except (OSError, ValueError) as exc:
        return [Finding(RULE, lock.LOCK_PATH, f"cannot be read: {exc}")]
    system = common.system(repo)
    if "error" in system:
        return [Finding(RULE, "featurely/online/keys.py", system["error"])]
    slots = system.get("slots", {})
    for ref, spec in specs.items():
        if not spec.locked:
            continue
        entry = entries.get(ref)
        if not entry:
            findings.append(Finding(RULE, spec.where, f"status {spec.status} but no entry in {lock.LOCK_PATH}"))
            continue
        record = lock.latest(entry)
        sha = lock.definition_hash(repo, spec)
        if sha != record["sha256"]:
            findings.append(Finding(RULE, spec.where, f"definition hash {lock.short(sha)} differs from "
                                                      f"{lock.LOCK_PATH} ({lock.short(record['sha256'])})"))
        current = slots.get(ref)
        if isinstance(current, dict) and "error" in current:
            findings.append(Finding(RULE, spec.where, f"the encoder gives no slot: {current['error']}"))
            continue
        locked = record["slot"]
        for part in sorted(set(current or {}) | set(locked or {})):
            now_text, then_text = lock.slot_text(current, part), lock.slot_text(locked, part)
            if now_text != then_text:
                findings.append(Finding(RULE, spec.where, f"slot {part} {now_text} differs from {lock.LOCK_PATH} "
                                                          f"({then_text})"))
    for ref, entry in entries.items():
        spec = specs.get(ref)
        if spec is None or not spec.locked:
            findings.append(Finding(RULE, f"{lock.LOCK_PATH}#{ref}", "entry for a version the registry does not "
                                                                    "publish"))
        for number, amendment in enumerate(entry.get("amendments") or [], start=1):
            missing = [k for k in ("sha256", "slot", "reason", "at") if k not in (amendment or {})]
            if missing:
                findings.append(Finding(RULE, f"{lock.LOCK_PATH}#{ref}", f"amendment {number} has no "
                                                                         f"{', '.join(missing)}"))
    return findings
