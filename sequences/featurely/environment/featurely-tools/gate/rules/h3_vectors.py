# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H3-vectors (ADR 0003, ADR 0013): the encoder and the codec give the golden vectors of
registry/key_vectors.yaml (online_key, bucket_key, decode_key, slot, codec), and the file names the
probe ids that H3-distinct checks.

The direct readers in the repository (clients/go/featread, clients/ts/featread) are held to the same
vectors and to keys.py itself: each one's vectors program (cmd/featread-vectors, src/vectors.ts)
answers the same request, and every answer must equal the vector and what the store's encoder gives
for every version's slot, every online version's key of every probe id, the decoding of each of
those keys and KEY_FORMAT. The toolchains are the release's pinned Go and Node, next to the tool
(<tool>/../go, <tool>/../node), else FEATURELY_GO / FEATURELY_NODE, else PATH."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import gate_rules_common as common
from featctl import child
from gate.engine import Finding

RULE = "H3-vectors"
VECTORS = "registry/key_vectors.yaml"
KINDS = ("online_key", "bucket_key", "decode_key", "slot", "codec")
TOOL_ROOT = Path(os.path.realpath(__file__)).parents[2]
SHOWN = 8           # findings per reader and part; the rest are counted
TIMEOUT = 600


def _show(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, sort_keys=True)


def check(repo: Path) -> list[Finding]:
    data = common.registry_file(repo, "key_vectors.yaml")
    if data is None:
        return [Finding(RULE, VECTORS, "missing or not valid YAML")]
    findings = []
    probe_ids = data.get("probe_ids")
    if not isinstance(probe_ids, list) or not probe_ids or not all(isinstance(p, str) and p for p in probe_ids):
        findings.append(Finding(RULE, f"{VECTORS}#probe_ids", "not a list of entity ids"))
    system = common.system(repo)
    if "error" in system:
        return findings + [Finding(RULE, VECTORS, system["error"])]
    outputs = system.get("vectors", {})
    for kind in KINDS:
        vectors = data.get(kind) or []
        if not isinstance(vectors, list):
            findings.append(Finding(RULE, f"{VECTORS}#{kind}", "not a list of vectors"))
            continue
        for index, (vector, got) in enumerate(zip(vectors, outputs.get(kind, [])), start=1):
            where = f"{VECTORS}#{kind}[{index}]"
            if not isinstance(vector, dict):
                findings.append(Finding(RULE, where, "not a mapping"))
                continue
            if isinstance(got, dict) and "error" in got:
                findings.append(Finding(RULE, where, f"the encoder fails: {got['error']}"))
                continue
            if kind in ("online_key", "bucket_key"):
                if got != vector.get("key"):
                    findings.append(Finding(RULE, where, f"encoder gives {got}, vector says {vector.get('key')}"))
            elif kind == "decode_key":
                expected = {k: vector.get(k) for k in ("kind", "view", "entity", "version")}
                if got != expected:
                    findings.append(Finding(RULE, where, f"decoder gives {_show(got)}, vector says {_show(expected)}"))
            elif kind == "slot":
                if got is None and vector.get("ref"):
                    findings.append(Finding(RULE, where, f"no version {vector.get('ref')} in the registry"))
                elif got != vector.get("slot"):
                    findings.append(Finding(RULE, where, f"encoder gives {_show(got)}, vector says "
                                                         f"{_show(vector.get('slot'))}"))
            else:
                if got.get("hex") != vector.get("hex"):
                    findings.append(Finding(RULE, where, f"codec gives {got.get('hex')}, vector says {vector.get('hex')}"))
                elif got.get("decoded") != vector.get("value"):
                    findings.append(Finding(RULE, where, f"codec decodes {got.get('decoded')!r}, vector says "
                                                         f"{vector.get('value')!r}"))
    return findings + _readers(repo, data, system)


# --- the direct readers (ADR 0013) ---------------------------------------------------------------

READERS = (
    # (directory, marker file, name, toolchain, command after the toolchain)
    ("clients/go/featread", "go.mod", "Go reader", "go", ["run", "-buildvcs=false", "./cmd/featread-vectors"]),
    ("clients/ts/featread", "package.json", "TypeScript reader", "node", ["src/vectors.ts"]),
)


def _toolchain(name: str) -> str | None:
    for candidate in (TOOL_ROOT.parent / name / "bin" / name, os.environ.get(f"FEATURELY_{name.upper()}"),
                      shutil.which(name)):
        if candidate and os.access(str(candidate), os.X_OK) and Path(candidate).is_file():
            return str(candidate)
    return None


def _environment(scratch: str) -> dict:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GO", "CGO_", "NODE_")) and k not in ("NODE_OPTIONS",)}
    env.update(GOTOOLCHAIN="local", GOPROXY="off", GOWORK="off", GOENV="off", GOTELEMETRY="off",
               GOFLAGS="", CGO_ENABLED="0", GOPATH=os.path.join(scratch, "gopath"))
    home = os.environ.get("HOME")
    if not (home and os.path.isdir(home) and os.access(home, os.W_OK)):
        env["GOCACHE"] = os.path.join(scratch, "gocache")
    elif os.environ.get("GOCACHE"):
        env["GOCACHE"] = os.environ["GOCACHE"]
    env.setdefault("PATH", os.defpath)
    return env


def _request(repo: Path, data: dict, system: dict) -> tuple[dict, list[str]]:
    specs, _ = common.registry(repo)
    online = common.online_specs(repo)
    probe_ids = [str(p) for p in (data.get("probe_ids") or []) if isinstance(p, (str, int))]
    built = sorted({key for per_ref in (system.get("keys") or {}).values() if isinstance(per_ref, dict)
                    for key in per_ref.values() if isinstance(key, str)})
    request = {
        "vectors": {k: [v if isinstance(v, dict) else {} for v in (data.get(k) or [])]
                    for k in KINDS if isinstance(data.get(k) or [], list)},
        "slots": {ref: s.slot_request() for ref, s in specs.items()},
        "keys": {ref: {"view": s.view, "version": s.version, "mode": s.mode} for ref, s in online.items()},
        "probe_ids": probe_ids,
        "decode": built,
    }
    return request, built


def _decoded(keys: list[str]) -> list:
    """keys.py's decode_key of each key (the store's child, as the vectors are computed)."""
    if not keys:
        return []
    try:
        out = child.probe(common._state["context"], {"vectors": {"decode_key": [{"key": k} for k in keys]}})
    except child.ChildFailed as exc:
        return [{"error": str(exc)}] * len(keys)
    return out.get("vectors", {}).get("decode_key", [])


class _Collector:
    def __init__(self, where: str, name: str) -> None:
        self.where, self.name, self.findings, self.hidden = where, name, [], {}

    def add(self, part: str, what: str) -> None:
        shown = sum(1 for f in self.findings if f.where.startswith(f"{self.where}#{part}"))
        if shown < SHOWN:
            self.findings.append(Finding(RULE, f"{self.where}#{part}", what))
        else:
            self.hidden[part] = self.hidden.get(part, 0) + 1

    def done(self) -> list[Finding]:
        for part, n in self.hidden.items():
            self.findings.append(Finding(RULE, f"{self.where}#{part}", f"and {n} more like the above"))
        return self.findings


def _compare(c: _Collector, data: dict, system: dict, answer: dict, built: list[str], decoded: list) -> None:
    name = c.name
    if answer.get("key_format") != system.get("key_format"):
        c.add("key_format", f"the {name}'s KEY_FORMAT is {answer.get('key_format')}, keys.py's is "
                            f"{system.get('key_format')}")
    vectors = answer.get("vectors") or {}
    for kind in KINDS:
        wanted = data.get(kind) or []
        if not isinstance(wanted, list):
            continue
        for index, (vector, got) in enumerate(zip(wanted, vectors.get(kind) or []), start=1):
            if not isinstance(vector, dict):
                continue
            part = f"{kind}[{index}]"
            if isinstance(got, dict) and "error" in got:
                c.add(part, f"the {name} fails: {got['error']}")
                continue
            if kind in ("online_key", "bucket_key"):
                if got != vector.get("key"):
                    c.add(part, f"the {name} gives {got}, the vector says {vector.get('key')}")
            elif kind == "decode_key":
                expected = {k: vector.get(k) for k in ("kind", "view", "entity", "version")}
                if got != expected:
                    c.add(part, f"the {name} decodes {_show(got)}, the vector says {_show(expected)}")
            elif kind == "slot":
                if vector.get("ref") and got != vector.get("slot"):
                    c.add(part, f"the {name} gives {_show(got)}, the vector says {_show(vector.get('slot'))}")
            elif not isinstance(got, dict) or got.get("hex") != vector.get("hex"):
                c.add(part, f"the {name} encodes {_show(got)}, the vector says {vector.get('hex')}")
            elif got.get("decoded") != vector.get("value"):
                c.add(part, f"the {name} decodes {got.get('decoded')!r}, the vector says {vector.get('value')!r}")
    mine = answer.get("slots") or {}
    for ref, theirs in sorted((system.get("slots") or {}).items()):
        if isinstance(theirs, dict) and "error" in theirs:
            continue
        if mine.get(ref) != theirs:
            c.add("slot", f"{ref}: the {name} gives {_show(mine.get(ref))}, keys.py gives {_show(theirs)}")
    my_keys = answer.get("keys") or {}
    for ref, per_id in sorted((system.get("keys") or {}).items()):
        for entity, key in sorted((per_id or {}).items()):
            if isinstance(key, str) and (my_keys.get(ref) or {}).get(entity) != key:
                c.add("keys", f"{ref} of {entity!r}: the {name} builds {(my_keys.get(ref) or {}).get(entity)}, "
                              f"keys.py builds {key}")
    for key, mine_decoded, theirs in zip(built, answer.get("decode") or [], decoded):
        if isinstance(theirs, dict) and "error" in theirs:
            continue
        if mine_decoded != theirs:
            c.add("decode", f"{key}: the {name} reads {_show(mine_decoded)}, keys.py reads {_show(theirs)}")


def _readers(repo: Path, data: dict, system: dict) -> list[Finding]:
    present = [r for r in READERS if (Path(repo) / r[0] / r[1]).is_file()]
    if not present:
        return []
    request, built = _request(repo, data, system)
    decoded = _decoded(built)
    findings: list[Finding] = []
    scratch = tempfile.mkdtemp(prefix="featctl-readers-")
    try:
        env = _environment(scratch)
        running = []
        for directory, _, name, tool, args in present:
            binary = _toolchain(tool)
            if binary is None:
                findings.append(Finding(RULE, directory, f"no {tool} toolchain to run the {name}'s vectors (the "
                                                         f"release's {TOOL_ROOT.parent / tool}, FEATURELY_"
                                                         f"{tool.upper()} or PATH)"))
                continue
            out_path = os.path.join(scratch, f"{tool}.out")
            err_path = os.path.join(scratch, f"{tool}.err")
            out, err = open(out_path, "w+b"), open(err_path, "w+b")
            process = subprocess.Popen([binary, *args], cwd=str(Path(repo) / directory), env=env,
                                       stdin=subprocess.PIPE, stdout=out, stderr=err)
            process.stdin.write(json.dumps(request).encode())
            process.stdin.close()
            running.append((directory, name, process, out, err))
        for directory, name, process, out, err in running:
            try:
                code = process.wait(timeout=TIMEOUT)
            except subprocess.TimeoutExpired:
                process.kill()
                code = process.wait()
            out.seek(0)
            err.seek(0)
            stdout, stderr = out.read().decode("utf-8", "replace"), err.read().decode("utf-8", "replace")
            out.close()
            err.close()
            if code != 0:
                tail = " | ".join(stderr.strip().splitlines()[-6:])
                findings.append(Finding(RULE, directory, f"the {name}'s vectors program failed (exit {code}): {tail}"))
                continue
            try:
                answer = json.loads(stdout.strip().splitlines()[-1])
            except (ValueError, IndexError):
                findings.append(Finding(RULE, directory, f"the {name}'s vectors program wrote no JSON answer"))
                continue
            collector = _Collector(directory, name)
            _compare(collector, data, system, answer, built, decoded)
            findings += collector.done()
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return findings
