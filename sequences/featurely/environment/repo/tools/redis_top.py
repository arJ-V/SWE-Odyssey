"""What the online store holds, by kind of key and view (an operator's view of Redis).

    python3 tools/redis_top.py

Walks every key of the store with SCAN (never KEYS, which the store's Redis user may not run) and
prints, per kind and view, the keys, the fields and the largest hash.
"""

from __future__ import annotations

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from featurely import config  # noqa: E402
from featurely.online import keys  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    r = config.load().redis()
    counts = collections.Counter()
    fields = collections.Counter()
    largest: dict = {}
    seen = set()
    for key in r.scan_iter(match=keys.store_pattern(), count=1000):
        if key in seen:
            continue
        seen.add(key)
        decoded = keys.decode_key(key)
        if decoded is None:
            continue
        group = (decoded.kind, decoded.view or "/".join(decoded.parts[:1]))
        counts[group] += 1
        if r.type(key) == b"hash":
            size = r.hlen(key)
            fields[group] += size
            if size > largest.get(group, ("", 0))[1]:
                largest[group] = (key.decode(), size)
    print(f"{'KIND':10} {'VIEW':20} {'KEYS':>8} {'FIELDS':>8}  LARGEST")
    for group in sorted(counts):
        name, size = largest.get(group, ("", 0))
        print(f"{group[0]:10} {group[1]:20} {counts[group]:8} {fields[group]:8}  {name} ({size})" if name else
              f"{group[0]:10} {group[1]:20} {counts[group]:8} {fields[group]:8}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
