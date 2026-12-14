"""Helpers of the nanolm graders (the same file in every ticket's tests/; master copy in
sequences/nanolm/testing/nl_lib.py, copied by testing/sync_helpers.sh with lm_gate/ and
production_facts.json).

What graders trust (docs/design/nanolm/SEQUENCE.md 2.3):

- **Production** comes from the grade-time reset (`reset_services = true`): both services are
  restored before run.sh; nothing made by hand reaches grading.
- **The previous release**: the start tree (`cg.start_repo()`, the base plus the earlier
  references) is deployed first with the grader venv's interpreter, as `nobody` with the builder
  identity (`deployed()`), then the grading copy's deploy runs the same way: its release jobs are the
  system under test. Both happen once per grading run (a marker in lmgrader's run home), so the
  regression checks of earlier tickets see the same system.
- **Reads**: the registry through the read-only role `lmreader` (pg_read_all_data) with a fixed
  search path, never through code of the tree; blobs through the platform's blob_client with the
  verifier key; shards and tokenizers decoded by the reference readers below, never by the tree's.
- **The gate**: the frozen copy of lm-gate shipped beside this file (`lm_gate/`), run as lmgrader.
- **Code under test** (model-side checks, the house tool's output) runs as `nobody` with the
  builder identity in a private copy of the grading tree (`run_tree()`).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_LIB"])
import compose_grader as cg  # noqa: E402

HERE = Path(__file__).resolve().parent
FACTS = json.loads((HERE / "production_facts.json").read_text())
PY = "/opt/atlas-grader/bin/python"
GRADER = "lmgrader"
BUCKET = "nanolm"
THREADS = {"OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}


# --- grader scratch out of the next agent's reach (as workdock's wd_lib) ----------------------------

def _grade_named(path):
    moved = path.with_name("odyssey-grade-" + path.name)
    path.rename(moved)
    return moved


def _grade_repo_copy(*args, **kwargs):
    copy = _platform_repo_copy(*args, **kwargs)
    return _grade_named(copy.parent) / copy.name


def _grade_scratch(*args, **kwargs):
    return _grade_named(_platform_scratch(*args, **kwargs))


if not getattr(cg.repo_copy, "odyssey_grade", False):
    _platform_repo_copy, _platform_scratch = cg.repo_copy, cg.scratch
    _grade_repo_copy.odyssey_grade = _grade_scratch.odyssey_grade = True
    cg.repo_copy, cg.scratch = _grade_repo_copy, _grade_scratch


# --- the registry, read-only ---------------------------------------------------------------------------

_CONN = None


def reader():
    global _CONN
    import psycopg
    from psycopg.rows import dict_row
    if _CONN is None or _CONN.closed:
        ident = cg.identity("verifier")
        _CONN = psycopg.connect(host=ident.get("PGHOST", "registry"), port=int(ident.get("PGPORT", "5432")),
                                dbname="nanolm", user=ident["NL_READER_USER"], password=ident["NL_READER_PASSWORD"],
                                options="-c search_path=pg_catalog,pg_temp -c default_transaction_read_only=on",
                                autocommit=True, row_factory=dict_row, connect_timeout=10)
    return _CONN


def q(sql: str, params=None) -> list[dict]:
    with reader().cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall()) if cur.description else []


def one(sql: str, params=None) -> dict | None:
    rows = q(sql, params)
    return rows[0] if rows else None


# --- the store, through the platform's client --------------------------------------------------------

_BLOB = None


def blobs():
    global _BLOB
    if _BLOB is None:
        import blob_client
        _BLOB = blob_client.BlobClient.from_env(cg.identity("verifier"))
    return _BLOB


def blob(sha: str) -> bytes:
    return blobs().get(BUCKET, f"cas/{sha}")


def blob_exists(sha: str) -> bool:
    return blobs().head(BUCKET, f"cas/{sha}") is not None


def raw_records(prefix: str) -> list[dict]:
    out = []
    keys = sorted(o["key"] if isinstance(o, dict) else o for o in blobs().list(BUCKET, prefix))
    for key in keys:
        name = key.rsplit("/", 1)[-1]
        if name.startswith("part-") and name.endswith(".jsonl"):
            out += [json.loads(line) for line in blobs().get(BUCKET, key).decode().splitlines() if line.strip()]
    return out


# --- reference readers (frozen; never the tree's) ------------------------------------------------------

def read_v1(data: bytes) -> list[dict]:
    if data[:4] != b"NLS1":
        raise ValueError("not a v1 shard")
    (count,) = struct.unpack_from("<I", data, 4)
    pos, docs = 8, []
    for _ in range(count):
        (klen,) = struct.unpack_from("<H", data, pos)
        pos += 2
        key = data[pos:pos + klen].decode()
        pos += klen
        (n,) = struct.unpack_from("<I", data, pos)
        pos += 4
        toks = list(struct.unpack_from(f"<{n}H", data, pos))
        pos += 2 * n
        docs.append({"key": key, "tokens": toks})
    return docs


def read_v2(data: bytes) -> list[dict]:
    if data[:4] != b"NLS2":
        raise ValueError("not a v2 shard")
    (hlen,) = struct.unpack_from("<I", data, 4)
    header = json.loads(data[8:8 + hlen])
    pos = 8 + hlen
    total = sum(int(d["n"]) for d in header["docs"])
    toks = struct.unpack_from(f"<{total}H", data, pos)
    pos += 2 * total
    mask = data[pos:pos + total] if header.get("mask") else None
    out, at = [], 0
    for d in header["docs"]:
        n = int(d["n"])
        doc = {"key": d["key"], "tokens": list(toks[at:at + n])}
        if d.get("turns") is not None:
            doc["turns"] = [tuple(t) for t in d["turns"]]
        for extra in ("aliases", "tombstone"):
            if extra in d:
                doc[extra] = d[extra]
        if mask is not None:
            doc["mask"] = list(mask[at:at + n])
        out.append(doc)
        at += n
    return out


def read_shard(data: bytes) -> list[dict]:
    return read_v1(data) if data[:4] == b"NLS1" else read_v2(data)


def set_row(name: str) -> dict | None:
    return one("SELECT * FROM lm.shard_sets WHERE name = %s", (name,))


def manifest(name: str) -> dict:
    row = set_row(name)
    assert row is not None, f"no shard set {name} in the registry"
    return json.loads(blob(row["manifest"]))


def set_docs(name: str) -> list[dict]:
    docs = []
    for shard in manifest(name)["shards"]:
        docs += read_shard(blob(shard["sha"]))
    return docs


def eval_members(name: str) -> list[dict]:
    row = one("SELECT artifact FROM lm.eval_sets WHERE name = %s", (name,))
    assert row is not None, f"no eval set {name}"
    return read_shard(blob(row["artifact"]))


def tokenizer(name: str) -> dict:
    row = one("SELECT artifact FROM lm.tokenizers WHERE name = %s", (name,))
    assert row is not None, f"no tokenizer {name}"
    return json.loads(blob(row["artifact"]))


def decode(tok: dict, ids) -> str:
    vocab = {i: bytes([i]) for i in range(256)}
    for k, (a, b) in enumerate(tok["merges"]):
        vocab[256 + k] = vocab[a] + vocab[b]
    inv = {v: k for k, v in tok["specials"].items()}
    out = b""
    for i in ids:
        out += inv[i].encode() if i in inv else vocab.get(i, b"?")
    return out.decode("utf-8", errors="replace")


def tensors(sha: str) -> dict:
    import torch
    return torch.load(io.BytesIO(blob(sha)), map_location="cpu", weights_only=True)


def ckpt_row(name: str) -> dict | None:
    return one("SELECT * FROM lm.checkpoints WHERE name = %s", (name,))


# --- deploys: the previous release, then the grading copy's -------------------------------------------

def _tree_digest(tree: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(tree.rglob("*")):
        if p.is_file() and not p.is_symlink() and ".git" not in p.parts and "__pycache__" not in p.parts:
            h.update(str(p.relative_to(tree)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def lmctl(tree: Path, *args: str, timeout: float = 600, user: str = "nobody") -> tuple[int, str]:
    """The house tool of `tree`, as `nobody` with the builder identity, with the grader's interpreter."""
    return cg.run_repo(PY, "-I", "bin/lmctl", *args, tree=tree, timeout=timeout, env=THREADS)


def deployed() -> dict:
    """Deploy the start tree, then the grading copy (once per grading run); return what happened."""
    marker = cg.run_home(GRADER) / f"nl-deploy-{_tree_digest(cg.repo())}.json"
    if marker.is_file():
        return json.loads(marker.read_text())
    start = cg.repo_copy(cg.start_repo(), owner="nobody")
    code, out = lmctl(start, "deploy", "--all", timeout=900)
    if code != 0:
        raise RuntimeError(f"the start tree's deploy failed (exit {code}):\n{out[-3000:]}")
    grading = cg.repo_copy(cg.repo(), owner="nobody")
    code2, out2 = lmctl(grading, "deploy", "--all", timeout=900)
    result = {"start": code, "grading": code2, "output": out2[-6000:]}
    marker.write_text(json.dumps(result))
    return result


def require_deploy() -> dict:
    result = deployed()
    if result["grading"] != 0:
        pytest.fail(f"lmctl deploy of the graded tree failed (exit {result['grading']}):\n{result['output'][-2500:]}")
    return result


def jobs_after(number: int) -> list[dict]:
    return q("SELECT number, name, kind, summary FROM lm.jobs_applied WHERE number > %s ORDER BY number", (number,))


def built_by_job(row: dict) -> bool:
    return row.get("built_by_job") is not None and one(
        "SELECT 1 AS x FROM lm.jobs_applied WHERE number = %s", (row["built_by_job"],)) is not None


# --- code under test ----------------------------------------------------------------------------------

def run_tree(*args: str, timeout: float = 600, tree: Path | None = None) -> tuple[int, str]:
    """A command in a private copy of the grading tree, as nobody, builder identity, one thread."""
    return cg.run_repo(*args, tree=tree, timeout=timeout, env=THREADS)


def run_python(code: str, *, timeout: float = 600, tree: Path | None = None) -> tuple[int, str]:
    """Python code run in (a copy of) the grading tree as nobody, with the tree on sys.path."""
    prelude = "import sys, os; sys.path.insert(0, os.getcwd())\n"
    return run_tree(PY, "-I", "-c", prelude + code, timeout=timeout, tree=tree)


def grading_tree() -> Path:
    return cg.repo_copy(cg.repo(), owner="nobody")


# --- the gate -----------------------------------------------------------------------------------------

def gate(tree: Path | None = None) -> tuple[int, str]:
    tree = tree or cg.repo_copy(cg.repo())
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from lm_gate.cli import main; "
            "sys.exit(main(['--repo', sys.argv[2]]))")
    lib = cg.scratch(GRADER)
    import shutil
    shutil.copytree(HERE / "lm_gate", lib / "lm_gate")
    for p in [lib, *lib.rglob("*")]:
        p.chmod(0o755 if p.is_dir() else 0o644)
    done = cg.run(PY, "-I", "-c", code, str(lib), str(tree), user=GRADER, timeout=300)
    return done.returncode, done.stdout + done.stderr


def check_verify(allowed_gate_changes: bool = False) -> None:
    code, out = gate()
    assert code == 0, f"lm-gate (frozen) on the graded tree:\n{out[-3000:]}"
    if not allowed_gate_changes:
        changed = cg.changed_since_start(["gate.toml"])
        assert not changed, f"gate.toml differs from the start tree: {changed}"


# --- reference prep (frozen copies of the base rules, ADR 0004) ---------------------------------------

import re as _re
import hashlib as _hl

_TRAILING = _re.compile(r"[ \t]+\n")
_BLANKS = _re.compile(r"\n{3,}")


def ref_normalise(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = _TRAILING.sub("\n", value)
    value = _BLANKS.sub("\n\n", value)
    return value.strip()


def ref_in_eval(salt: str, key: str, permille: int) -> bool:
    digest = _hl.blake2b(f"{salt}\x00{key}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big") % 1000 < permille


def ref_exact(docs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """(key, normalised text) pairs: the first key (in key order) of each text kept."""
    seen, kept = set(), []
    for key, text in sorted(docs):
        h = _hl.sha256(text.encode("utf-8")).hexdigest()
        if h not in seen:
            seen.add(h)
            kept.append((key, text))
    return kept


_PRIME = (1 << 31) - 1


def _ref_coeffs(n=64):
    a, b = [], []
    for k in range(n):
        d = _hl.blake2b(f"minhash:{k}".encode(), digest_size=8).digest()
        a.append(int.from_bytes(d[:4], "big") % (_PRIME - 1) + 1)
        b.append(int.from_bytes(d[4:], "big") % _PRIME)
    return a, b


def ref_near(docs: list[tuple[str, str]], threshold: float = 0.8, size: int = 5, bands: int = 16, perms: int = 64
             ) -> list[tuple[str, str]]:
    """MinHash near-duplicate removal as ADR 0004 describes it (the base's parameters)."""
    import numpy as np
    A, B = (np.array(x, dtype=np.int64) for x in _ref_coeffs(perms))

    def shingles(t):
        t = " ".join(t.lower().split())
        return {t} if len(t) <= size else {t[i:i + size] for i in range(len(t) - size + 1)}

    ordered = sorted(docs)
    sh = [shingles(t) for _, t in ordered]
    rows = perms // bands
    buckets, dropped = {}, set()
    for i, s in enumerate(sh):
        hs = np.array([int.from_bytes(_hl.blake2b(x.encode(), digest_size=4).digest(), "big") % _PRIME
                       for x in sorted(s)], dtype=np.int64)
        sig = ((np.outer(A, hs) + B[:, None]) % _PRIME).min(axis=1) if hs.size else np.zeros(perms, dtype=np.int64)
        keys = [(band, sig[band * rows:(band + 1) * rows].tobytes()) for band in range(bands)]
        cands = set()
        for k in keys:
            cands.update(buckets.get(k, ()))
        if any(j not in dropped and len(s & sh[j]) / len(s | sh[j]) >= threshold for j in sorted(cands)):
            dropped.add(i)
            continue
        for k in keys:
            buckets.setdefault(k, []).append(i)
    return [d for i, d in enumerate(ordered) if i not in dropped]


# --- fresh raw drops written by the grader (with the builder's identity, as a source delivers) --------

def write_raw(tree: Path, files: list[tuple[str, str]]) -> None:
    """Put (key, text) objects into the store as the builder (a delivery under raw/)."""
    code = ("import io, json, os\nfrom minio import Minio\n"
            "ep = os.environ['AWS_ENDPOINT_URL_S3'].split('://', 1)[1]\n"
            "c = Minio(ep, access_key=os.environ['AWS_ACCESS_KEY_ID'], secret_key=os.environ['AWS_SECRET_ACCESS_KEY'], "
            "secure=False, region=os.environ.get('AWS_REGION', 'us-east-1'))\n"
            f"for key, body in json.loads({json.dumps(json.dumps(files))}):\n"
            "    data = body.encode()\n"
            "    c.put_object(os.environ.get('NANOLM_BUCKET', 'nanolm'), key, io.BytesIO(data), len(data))\n"
            "print('WROTE')\n")
    rc, out = run_python(code, tree=tree)
    assert rc == 0 and "WROTE" in out, f"writing a raw drop failed:\n{out[-1500:]}"


def drop_files(prefix: str, source: str, records: list[dict], **manifest_extra) -> list[tuple[str, str]]:
    body = "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in records) + "\n"
    manifest = {"source": source, "date": prefix.rstrip("/").rsplit("/", 1)[-1], "records": len(records),
                "parts": ["part-0001.jsonl"], **manifest_extra}
    return [(prefix + "part-0001.jsonl", body), (prefix + "manifest.json", json.dumps(manifest, sort_keys=True))]


def build_unregistered(tree: Path, source: str, batches: list[str]) -> list[dict]:
    """`lmctl data build` of the tree: a trial build into a local directory (nothing registered); the
    built documents, by the reference readers."""
    out_dir = "odyssey-grade-build"
    rc, out = lmctl(tree, "data", "build", source, "--batches", *batches, "--out", out_dir)
    assert rc == 0, f"`lmctl data build {source}` failed:\n{out[-2000:]}"
    path = tree / out_dir
    assert (path / "manifest.json").is_file(), f"the trial build wrote no manifest:\n{out[-1500:]}"
    docs = []
    for shard in json.loads((path / "manifest.json").read_text())["shards"]:
        docs += read_shard((path / shard["sha"]).read_bytes())
    return docs
