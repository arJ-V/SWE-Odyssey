"""Install the graders' own Python: a standalone CPython 3.12.8 build (python-build-standalone,
release 20241219, linked against nothing but the C library), pinned by sha256, into a directory.

    python3 install_python.py <docker TARGETARCH> <directory>

Run at image build time (the build has the network); nothing in a trial downloads anything.
"""

import hashlib
import io
import sys
import tarfile
import urllib.request
from pathlib import Path

RELEASE = "20241219"
VERSION = "3.12.8"
BUILDS = {
    "amd64": ("x86_64-unknown-linux-gnu", "698e53b264a9bcd35cfa15cd680c4d78b0878fa529838844b5ffd0cd661d6bc2"),
    "arm64": ("aarch64-unknown-linux-gnu", "fb983ec85952513f5f013674fcbf4306b1a142c50fcfd914c2c3f00c61a874b0"),
}


def main() -> int:
    arch, target = sys.argv[1], Path(sys.argv[2])
    triple, digest = BUILDS[arch]
    name = f"cpython-{VERSION}+{RELEASE}-{triple}-install_only_stripped.tar.gz"
    url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{RELEASE}/{name}"
    data = urllib.request.urlopen(url, timeout=300).read()
    got = hashlib.sha256(data).hexdigest()
    if got != digest:
        raise SystemExit(f"{name}: sha256 {got}, expected {digest}")
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(target.parent, filter="tar")
    extracted = target.parent / "python"
    if extracted != target:
        extracted.rename(target)
    print(f"installed {name} into {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
