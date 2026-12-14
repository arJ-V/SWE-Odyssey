"""`dh drops`: the vendors' files as they landed."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import duckdb

from . import close_root, drops_root

DT = re.compile(r"dt=(\d{4}-\d{2}-\d{2})")


def _files(what: str) -> list[Path]:
    base = drops_root() / what if what else drops_root()
    return sorted(p for p in base.rglob("*") if p.is_file() and not p.name.startswith(("_", ".")))


def ls(what: str) -> int:
    files = _files(what)
    if not files:
        print(f"dh drops: nothing under {drops_root() / what}")
        return 1
    for path in files:
        rel = path.relative_to(drops_root())
        dt = DT.search(str(rel))
        print(f"{dt.group(1) if dt else '-':<10}  {path.stem:<16}  {path.stat().st_size:>9}  {rel}")
    print(f"({len(files)} file(s))")
    return 0


def head(feed: str, dt: str | None, n: int) -> int:
    files = [p for p in _files(feed) if not dt or f"dt={dt}" in str(p)]
    if not files:
        print(f"dh drops: no file of {feed}" + (f" on {dt}" if dt else ""))
        return 1
    path = files[0]
    print(f"== {path.relative_to(drops_root())}")
    if path.suffix == ".parquet":
        con = duckdb.connect()
        cur = con.execute(f"select * from read_parquet('{path}') limit {int(n)}")
        print(",".join(d[0] for d in cur.description))
        for row in cur.fetchall():
            print(",".join("" if v is None else str(v) for v in row))
        return 0
    with path.open(errors="replace") as fh:
        for i, line in enumerate(fh):
            if i > n:
                break
            print(line.rstrip("\n"))
    return 0


def mirror(to: str) -> int:
    """A sandbox copy of the drops and the close that can be edited (docs/runbooks/sandbox-drops.md)."""
    target = Path(to)
    if not target.is_absolute():
        target = Path.cwd() / target
    for name, source in (("drops", drops_root()), ("finance-close", close_root())):
        dest = target / name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(source, dest)
        for path in [dest, *dest.rglob("*")]:
            path.chmod(0o755 if path.is_dir() else 0o644)
    print(f"dh drops: mirrored into {target}")
    print(f"  DH_DROPS_ROOT={target / 'drops'} DH_CLOSE_ROOT={target / 'finance-close'} "
          f"DH_WAREHOUSE={target / 'warehouse.duckdb'} bin/dh build")
    return 0
