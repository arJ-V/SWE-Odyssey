"""B8 and B9 (PROBES-TODO 8), what can be checked before the base exists. No reference, gold patch
or released gatectl exists yet (BUILD phase 2), so this reads each ticket's "Touches" and
"Reference change" and classifies every path against the release-build allowlist (C6): Rust
sources under the five crates' src/ reach the build; data the deploy reads (gateway/, policies/,
errors/, db/) reaches the system through the trusted deploy; anything else is docs, tests or
tools. A manifest, build script, new crate or lock change would fail C6-build-inputs. It then
checks that each crate edge and vendored dependency the references name is in the probe
workspace's manifests (the base must have the same), and lists what B9 must run on each start
state once gatectl 4.2.0 exists.

    python3 B8.py [repo root]
"""
import re
import sys
import tomllib
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[4])
tickets = sorted((root / "docs/design/gatekeep/tickets").glob("GK-0*.md"))
ws = Path(__file__).resolve().parent / "ws"
SRC = re.compile(r"^crates/(gk-core|gk-auth|gk-policy|gk-limits|gk-gateway)/src/.+\.rs$")
DATA = re.compile(r"^(gateway|policies|errors|db)/")
BUILD_INPUT = re.compile(r"(Cargo\.(toml|lock)$|build\.rs$|^\.cargo/|rust-toolchain|^gate/)")
CRATE_DIR = {"gk-core": "crates/gk-core/src/", "gk-auth": "crates/gk-auth/src/", "gk-policy": "crates/gk-policy/src/",
             "gk-limits": "crates/gk-limits/src/", "gk-gateway": "crates/gk-gateway/src/"}

problems = 0
for t in tickets:
    text = t.read_text()
    touches = re.search(r"- Touches: (.*?)\n\n", text, re.S).group(1)
    paths, last_dir = [], None
    for raw in re.findall(r"`([^`]+)`", touches):
        p = raw.split(" ")[0]
        if p.startswith("crates/") or "/" in p:
            last_dir = p.rsplit("/", 1)[0] + "/" if p.endswith((".rs", ".toml", ".sql", ".md", ".sh")) else p
        elif p.endswith(".rs") and last_dir:
            p = last_dir + p
        elif p.endswith(".toml") and last_dir and last_dir.startswith(("gateway/", "policies/")):
            p = last_dir + p
        paths.append(p)
    classes = {"build (src/)": [], "deploy data": [], "docs/tests/tools": [], "BUILD INPUT": []}
    for p in paths:
        if BUILD_INPUT.search(p):
            classes["BUILD INPUT"].append(p)
        elif SRC.match(p):
            classes["build (src/)"].append(p)
        elif DATA.match(p) or p.startswith(("tenant-isolation", "bundles.lock")):
            classes["deploy data"].append(p)
        else:
            classes["docs/tests/tools"].append(p)
    problems += len(classes["BUILD INPUT"])
    print(f"{t.stem}: " + "; ".join(f"{k} {len(v)}" for k, v in classes.items()))
    if classes["BUILD INPUT"]:
        print(f"    would fail C6-build-inputs: {classes['BUILD INPUT']}")
    odd = [p for p in classes["docs/tests/tools"] if p.startswith("crates/")]
    if odd:
        print(f"    under crates/ but not built by the grader (fine if tests): {odd}")

# Crate edges and vendored dependencies the references name.
needs = {
    "GK-01": [("gk-policy", "gk-core")],                      # reload counts in gk_core::metrics
    "GK-02": [("gk-limits", "dashmap"), ("gk-limits", "gk-core"), ("gk-gateway", "gk-limits")],
    "GK-03": [("gk-gateway", "gk-core")],                     # path::canonicalize from the normalize slot
    "GK-04": [("gk-auth", "hmac"), ("gk-auth", "sha2"), ("gk-auth", "base64"), ("gk-auth", "gk-core"),
              ("gk-limits", "gk-auth")],                      # caveat HMACs; key.rs keys by Principal
    "GK-05": [("gk-limits", "gk-auth")],                      # KEY_KINDS actor reads Principal::actor()
    "GK-08": [("gk-limits", "tokio"), ("gk-limits", "gk-core"), ("gk-gateway", "gk-core")],  # Semaphore; metrics; TrackedBody
}
deps = {}
for c in ["gk-core", "gk-auth", "gk-policy", "gk-limits", "gk-gateway"]:
    m = tomllib.loads((ws / "crates" / c / "Cargo.toml").read_text())
    deps[c] = set(m.get("dependencies", {}))
deps["gk-gateway"] |= set()
tokio_features = tomllib.loads((ws / "Cargo.toml").read_text())["workspace"]["dependencies"]["tokio"]["features"]
print("crate edges and vendored crates the references use:")
for ticket, edges in needs.items():
    missing = [f"{a} -> {b}" for a, b in edges if b not in deps[a]]
    problems += len(missing)
    print(f"  {ticket}: {len(edges)} needed, missing: {missing or 'none'}")
print(f"  tokio features in the workspace: {tokio_features} (GK-08's Semaphore needs 'sync')")
print("B9, to run on every start state once the released gatectl 4.2.0 exists (phase 2):")
for line in ("verify, audit-routes, check-policy and deploy --component config,policies on each start state and grading copy",
             "limits.toml with params jsonb as GK-02 (token_bucket per tier) and GK-08 (caps per plan) write them",
             "key = \"tenant\" on standard, bulk and legacy (GK-08) and key = \"actor\" on legacy (GK-05): H4-limit-key reads KEY_KINDS from the tree",
             "matrix-test with GK-07's matrix, children minted through the gateway (credential kinds root, key, child)"):
    print(f"  - {line}")
sys.exit(1 if problems else 0)
