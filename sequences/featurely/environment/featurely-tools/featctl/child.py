# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""Running the store's entry points in child processes.

The tool never imports the store. To run an entry point it starts

    python -I -B <the tool>/featctl/child.py <repo> <request.json> <result.json>

(this file, from the tool's own release, not from the repository), which puts the repository on its
own path, imports the entry point and calls it, as

    entry(cfg, *args, **kwargs)     cfg = featurely.config.load(tool=<the tool's decisions>);
                                    the return value comes back as JSON
    entry(argv) -> int              consumers' main and plugin commands: the exit code

Errors the store raises on purpose carry an exit code (featurely.errors): 1, or 2 for a request it
cannot serve. A few tasks of the tool itself (`tool:...`) also run here because they need values
only the store's code can compute: slots, encoder outputs, codec tags, the SQL contract.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

CONTRACT_AS_OF = dt.datetime(2026, 3, 2)


class ChildFailed(Exception):
    def __init__(self, entry: str, code: int) -> None:
        super().__init__(f"{entry} exited with {code}")
        self.entry, self.code = entry, code


# --- the tool's side ------------------------------------------------------------------------------

def _run(ctx, request: dict) -> tuple[int, object]:
    work = Path(tempfile.mkdtemp(prefix="featctl-child-"))
    try:
        (work / "request.json").write_text(json.dumps(request), encoding="utf-8")
        command = [sys.executable, "-I", "-B", str(Path(os.path.realpath(__file__))), str(ctx.repo),
                   str(work / "request.json"), str(work / "result.json")]
        sys.stdout.flush()
        code = subprocess.run(command, env=ctx.child_env()).returncode
        result_path = work / "result.json"
        result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else None
        return code, result
    finally:
        shutil.rmtree(work, ignore_errors=True)


def call(ctx, entry: str, *args, tool: dict | None = None, **kwargs):
    """Run entry(cfg, *args, **kwargs) in a child; its result. ChildFailed when it fails."""
    code, result = _run(ctx, {"entry": entry, "mode": "call", "args": list(args), "kwargs": kwargs,
                              "tool": tool or {}})
    if code != 0:
        raise ChildFailed(entry, code)
    return result


def run_main(ctx, entry: str, argv: list[str], tool: dict | None = None) -> int:
    """Run entry(argv) -> int in a child; its exit code."""
    code, _ = _run(ctx, {"entry": entry, "mode": "main", "argv": list(argv), "tool": tool or {}})
    return code


def probe(ctx, request: dict) -> dict:
    """Values only the store's code can compute (see _probe)."""
    return call(ctx, "tool:probe", request)


# --- the child's side -----------------------------------------------------------------------------

def _jsonable(value):
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _jsonable(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = sorted(value) if isinstance(value, (set, frozenset)) else value
        return [_jsonable(v) for v in items]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def _guard(compute):
    try:
        return compute()
    except Exception as exc:  # noqa: BLE001 - reported to the tool as data
        return {"error": f"{type(exc).__name__}: {exc}"}


def _describe_sql(repo: Path, items: dict) -> dict:
    """The SQL contract: run each feature SQL against an empty in-memory store built from
    featurely/offline/staging.sql, with the known_* relations of featurely.offline.known; the
    columns (name, type) each one returns, or its error."""
    import duckdb
    from featurely.offline import known
    home = tempfile.mkdtemp(prefix="featctl-duckdb-")
    con = duckdb.connect(":memory:")
    con.execute(f"SET home_directory = '{home}'")
    con.execute("SET TimeZone = 'UTC'")
    out = {}
    try:
        con.execute((repo / "featurely" / "offline" / "staging.sql").read_text(encoding="utf-8"))
        known.recreate(con, CONTRACT_AS_OF)
    except Exception as exc:  # noqa: BLE001
        return {ref: {"error": f"the staging schema does not build: {exc}"} for ref in items}
    for ref, rel in items.items():
        def describe(rel=rel):
            sql = (repo / rel).read_text(encoding="utf-8").strip().rstrip(";")
            con.execute(f"CREATE OR REPLACE TEMP TABLE contract_probe AS SELECT * FROM (\n{sql}\n) AS q",
                        {"as_of": CONTRACT_AS_OF})
            return {"columns": [[row[0], row[1]] for row in con.execute("DESCRIBE contract_probe").fetchall()]}
        out[ref] = _guard(describe)
    shutil.rmtree(home, ignore_errors=True)
    return out


def _vector(kind: str, vector: dict, slot_requests: dict):
    from featurely.online import codec, keys
    if kind == "online_key":
        return keys.online_key(vector["view"], str(vector["entity"]), int(vector.get("version", 1)))
    if kind == "bucket_key":
        return keys.bucket_key(vector["view"], str(vector["entity"]), int(vector.get("version", 1)))
    if kind == "decode_key":
        decoded = keys.decode_key(vector["key"])
        return None if decoded is None else {"kind": decoded.kind, "view": decoded.view,
                                             "entity": decoded.entity_id, "version": decoded.version}
    if kind == "slot":
        request = slot_requests.get(vector.get("ref"))
        return None if request is None else keys.slot(request)
    if kind == "codec":
        encoded = codec.encode(vector["value"], vector["dtype"]).hex()
        return {"hex": encoded, "decoded": codec.decode(bytes.fromhex(str(vector["hex"])))}
    raise ValueError(f"unknown vector kind {kind!r}")


def _probe(repo: Path, request: dict) -> dict:
    from featurely.online import codec, keys
    out: dict = {}
    if request.get("key_format"):
        out["key_format"] = _guard(lambda: keys.KEY_FORMAT)
    if "slots" in request:
        out["slots"] = {ref: _guard(lambda spec=spec: keys.slot(spec)) for ref, spec in request["slots"].items()}
    if "keys" in request:
        def key_of(spec, entity):
            build = keys.bucket_key if spec["mode"] == "streaming" else keys.online_key
            return build(spec["view"], entity, int(spec["version"]))
        out["keys"] = {ref: {entity: _guard(lambda s=spec, e=entity: key_of(s, e)) for entity in request["probe_ids"]}
                       for ref, spec in request["keys"].items()}
    if "vectors" in request:
        out["vectors"] = {kind: [_guard(lambda k=kind, v=v: _vector(k, v, request.get("slots", {}))) for v in vectors]
                          for kind, vectors in request["vectors"].items()}
    if "codec" in request:
        out["codec"] = {dtype: _guard(lambda d=dtype: codec.tag_for(d)) for dtype in request["codec"]}
    if "sql" in request:
        out["sql"] = _describe_sql(repo, request["sql"])
    return out


def _child_main() -> int:
    repo, request_path, result_path = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    sys.path.insert(0, str(repo))
    with open(request_path, encoding="utf-8") as handle:
        request = json.load(handle)
    entry = request["entry"]
    try:
        if entry == "tool:probe":
            result = _probe(repo, request["args"][0])
        else:
            import importlib
            module_name, function_name = entry.split(":", 1)
            function = getattr(importlib.import_module(module_name), function_name)
            if request["mode"] == "main":
                code = function(list(request["argv"]))
                return int(code or 0)
            from featurely import config
            cfg = config.load(tool=request.get("tool") or {})
            result = function(cfg, *request.get("args", []), **request.get("kwargs", {}))
        fd = os.open(result_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(_jsonable(result), out)
        return 0
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001
        code = getattr(exc, "exit_code", None)
        if isinstance(code, int) and not isinstance(exc, KeyboardInterrupt):
            print(f"featctl: {exc}", file=sys.stderr, flush=True)
            return code
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(_child_main())
