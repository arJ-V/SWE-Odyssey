# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H3-distinct (ADR 0003): no two online versions, and no two entities, write the same (key, field).

For every online version and every probe id of registry/key_vectors.yaml, the (key, field) pairs
where the version writes its values (batch: the value field; streaming: each counter field, for the
probe day and each input) are taken from the encoder (the key, for that id and version) and the
version's slot (the field), and must be pairwise different."""

from __future__ import annotations

from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H3-distinct"


def check(repo: Path) -> list[Finding]:
    system = common.system(repo)
    if "error" in system:
        return [Finding(RULE, "featurely/online/keys.py", system["error"])]
    findings = []
    specs = common.online_specs(repo)
    keys, slots = system.get("keys", {}), system.get("slots", {})
    owner: dict[tuple[str, str], tuple[str, str]] = {}
    for ref, spec in specs.items():
        slot = slots.get(ref)
        if not isinstance(slot, dict) or "error" in slot:
            continue
        if spec.mode == "streaming":
            template = (slot.get("counters") or [None, None])[1]
            inputs = (spec.spec.get("stream") or {}).get("inputs") or []
            fields = [str(template).replace("{day}", common.PROBE_DAY).replace("{input}", str(i)) for i in inputs]
        else:
            fields = [str((slot.get("value") or [None, None])[1])]
        for probe_id, key in (keys.get(ref) or {}).items():
            if isinstance(key, dict):
                findings.append(Finding(RULE, spec.where, f"the encoder fails for probe id {probe_id}: {key.get('error')}"))
                continue
            for field in fields:
                pair = (key, field)
                if pair in owner and owner[pair] != (ref, probe_id):
                    other_ref, other_id = owner[pair]
                    findings.append(Finding(RULE, spec.where, f"key {key} field {field} is also written by "
                                                              f"{other_ref} (probe id {other_id})"))
                else:
                    owner.setdefault(pair, (ref, probe_id))
    return findings
