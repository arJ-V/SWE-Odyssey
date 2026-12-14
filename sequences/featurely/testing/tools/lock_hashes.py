# hashes.py REPO [--fix REF...]: definition hashes the tool computes vs the lock's latest record.
import importlib.util, json, sys
from pathlib import Path
TOOL = Path(__file__).resolve().parents[2] / "environment" / "featurely-tools"
for name in ("featctl", "gate"):
    spec = importlib.util.spec_from_file_location(name, TOOL / name / "__init__.py", submodule_search_locations=[str(TOOL / name)])
    m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m)
from featctl import lock
repo = Path(sys.argv[1]); fix = sys.argv[3:] if len(sys.argv) > 2 and sys.argv[2] == "--fix" else []
specs, problems = lock.read_registry(repo)
data = json.loads((repo / "registry/registry.lock").read_text())
for ref, spec in specs.items():
    if not spec.locked: continue
    h = lock.definition_hash(repo, spec)
    entry = data["versions"][ref]; rec = (entry.get("amendments") or [entry])[-1]
    if rec["sha256"] != h:
        print("DIFF", ref, rec["sha256"][:12], "->", h[:12])
        if ref in fix:
            rec["sha256"] = h
if fix:
    (repo / "registry/registry.lock").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
print("checked", len(specs))
