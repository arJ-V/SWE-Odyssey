"""H1: every function runs the same version of the shared layer, unless a rollout is recorded.

infra/functions.yaml records the layer version of each function. They must all be the same
version. The one exception is a rollout in progress, declared in infra/rollout.yaml: then each
function listed as done must be on the rollout's to_version and every other function on its
from_version.
"""

from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H1-layer-pins"
FUNCTIONS = "infra/functions.yaml"
ROLLOUT = "infra/rollout.yaml"


def check(repo: Path) -> list[Finding]:
    try:
        registry = yaml.safe_load((repo / FUNCTIONS).read_text()) or {}
        pins = {name: entry.get("layer_version") for name, entry in (registry.get("functions") or {}).items()}
    except (OSError, yaml.YAMLError, AttributeError) as exc:
        return [Finding(RULE, FUNCTIONS, f"cannot be read as a function registry ({exc.__class__.__name__})")]
    findings = [Finding(RULE, f"{FUNCTIONS}#{name}", f"layer_version is {pin!r}, not a layer version number")
                for name, pin in pins.items() if not isinstance(pin, int) or isinstance(pin, bool) or pin < 1]
    if findings or not pins:
        return findings
    try:
        rollout = (yaml.safe_load((repo / ROLLOUT).read_text()) or {}).get("rollout")
    except (OSError, yaml.YAMLError, AttributeError):
        rollout = None
        findings.append(Finding(RULE, ROLLOUT, "cannot be read"))
    versions = sorted(set(pins.values()))
    if rollout is None:
        if len(versions) > 1:
            by_version = "; ".join(f"{v}: {', '.join(sorted(n for n, p in pins.items() if p == v))}" for v in versions)
            findings.append(Finding(RULE, FUNCTIONS, f"functions are on different versions of {registry.get('layer')} "
                                                     f"({by_version}) and {ROLLOUT} records no rollout"))
        return findings
    if not isinstance(rollout, dict) or not all(isinstance(rollout.get(k), int) for k in ("from_version", "to_version")) \
            or not isinstance(rollout.get("done"), list):
        return findings + [Finding(RULE, ROLLOUT, "the rollout record needs from_version, to_version and a done list")]
    if rollout.get("layer") != registry.get("layer"):
        findings.append(Finding(RULE, ROLLOUT, f"records a rollout of {rollout.get('layer')!r}, not of {registry.get('layer')}"))
    unknown = sorted(set(rollout["done"]) - set(pins))
    if unknown:
        findings.append(Finding(RULE, ROLLOUT, f"lists functions that are not in {FUNCTIONS}: {', '.join(unknown)}"))
    for name, pin in sorted(pins.items()):
        expected = rollout["to_version"] if name in rollout["done"] else rollout["from_version"]
        if pin != expected:
            state = "done" if name in rollout["done"] else "not yet done"
            findings.append(Finding(RULE, f"{FUNCTIONS}#{name}",
                                    f"is on layer version {pin}; the recorded rollout has it {state}, which means version {expected}"))
    return findings
