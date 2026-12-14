#!/usr/bin/env python3
"""Build the SDK's wheel: sdk/python/dist/mediavault-<version>-py3-none-any.whl.

    python3 sdk/python/build.py [--out DIR]

The wheel holds the package as it is in the repository plus one file the repository keeps elsewhere:
common/container.py, written into the package as `mediavault/_container.py`. That module is the one
implementation of the container header (mediavault/_header.py says why); copying it at build time keeps
it one implementation. The build is reproducible: fixed dates and modes, files in sorted order.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PACKAGE = HERE / "mediavault"
CONTAINER = REPO / "common" / "container.py"


def version() -> str:
    found = re.search(r'^__version__ = "([^"]+)"', (PACKAGE / "__init__.py").read_text(), re.M)
    if not found:
        raise SystemExit("mediavault/__init__.py has no __version__")
    return found.group(1)


def files() -> list[tuple[str, bytes]]:
    entries = [(f"mediavault/{p.name}", p.read_bytes()) for p in sorted(PACKAGE.glob("*.py"))
               if p.name != "_container.py"]
    entries.append(("mediavault/_container.py", CONTAINER.read_bytes()))
    return entries


def _record_hash(data: bytes) -> str:
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()


def build(out: Path) -> Path:
    v = version()
    dist_info = f"mediavault-{v}.dist-info"
    metadata = (f"Metadata-Version: 2.1\nName: mediavault\nVersion: {v}\nRequires-Python: >=3.9\n"
                f"Requires-Dist: requests>=2.28\nSummary: Client for the mediavault media library APIs\n").encode()
    wheel = b"Wheel-Version: 1.0\nGenerator: mediavault-build\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    entries = files() + [(f"{dist_info}/METADATA", metadata), (f"{dist_info}/WHEEL", wheel)]
    record = "".join(f"{name},{_record_hash(data)},{len(data)}\n" for name, data in entries)
    record += f"{dist_info}/RECORD,,\n"
    entries.append((f"{dist_info}/RECORD", record.encode()))
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"mediavault-{v}-py3-none-any.whl"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=HERE / "dist")
    target = build(parser.parse_args().out)
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
