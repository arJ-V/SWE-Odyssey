"""Dispatch's zone directory, for the people who change it (docs/runbooks/ops-board.md).

    python3 tools/zone_directory.py table [--desk D] [--file F]     the directory as a Markdown table
                                                                    (dispatch's wiki page is this)
    python3 tools/zone_directory.py diff OLD.yaml [NEW.yaml]        what a change to zones.yaml does:
                                                                    zones and desks added, removed,
                                                                    and every field that changed
    python3 tools/zone_directory.py lending [--file F]              which zones can lend couriers to
                                                                    which (the neighbour graph's groups)

NEW defaults to consumers/ops_board/zones.yaml; review a change with
`git show HEAD~1:consumers/ops_board/zones.yaml > /tmp/old.yaml` and `diff /tmp/old.yaml`. The script
reads the directory only: it never reads the online store or the landing area, so it says how
dispatch runs the zones, not what happened in them (`bin/featctl run ops_board` does that).
Problems are `bin/featctl run ops_board check`'s job; `diff` exits 1 when the new file has any.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from consumers.ops_board import directory as directory_module  # noqa: E402

FIELDS = ("name", "desk", "opened", "couriers", "neighbours", "status", "until", "retired", "busy_at",
          "watch_at", "note")


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = ", ".join(value)
    return str(value).replace("|", "\\|").replace("\n", " ")


def table(directory: directory_module.Directory, desk: str | None = None) -> str:
    """One Markdown table per desk, zones in id order."""
    out = []
    for d in directory.desks.values():
        if desk is not None and d.id != desk:
            continue
        zones = sorted(directory.desk_zones(d.id), key=lambda z: z.id)
        busy = f", busy at {d.busy_at}" if d.busy_at else ""
        out.append(f"## {_cell(d.name or d.id)} ({_cell(d.channel) or 'no channel'}{busy})\n")
        out.append("| Zone | Name | Opened | Evening crew | Status | Busy at | Neighbours | Note |")
        out.append("|---|---|---|---|---|---|---|---|")
        for z in zones:
            status = z.status + (f" until {z.until}" if z.until else "") + (f" from {z.retired}" if z.retired else "")
            out.append("| " + " | ".join(_cell(v) for v in (
                z.id, z.name, z.opened, z.couriers, status, z.busy_at or "", z.neighbours, z.note)) + " |")
        out.append("")
    return "\n".join(out)


def diff(old: directory_module.Directory, new: directory_module.Directory) -> list[str]:
    """Human lines: `+ zone`, `- zone`, `~ zone field: old -> new`, the same for desks."""
    lines = []
    for kind, before, after, fields in (("desk", old.desks, new.desks, ("name", "channel", "busy_at", "watch_at")),
                                        ("zone", old.zones, new.zones, FIELDS)):
        for key in sorted(set(after) - set(before)):
            lines.append(f"+ {kind} {key}")
        for key in sorted(set(before) - set(after)):
            lines.append(f"- {kind} {key}")
        for key in sorted(set(before) & set(after)):
            a, b = before[key].as_dict(), after[key].as_dict()
            for field in fields:
                if a.get(field) != b.get(field):
                    lines.append(f"~ {kind} {key} {field}: {_cell(a.get(field)) or '(none)'} -> "
                                 f"{_cell(b.get(field)) or '(none)'}")
    return lines


def lending_groups(directory: directory_module.Directory) -> list[list[str]]:
    """The connected groups of running zones under the neighbour relation (retired zones left out):
    couriers can be lent along a chain of neighbours within a group, never across groups."""
    running = {z.id for z in directory.zones.values() if z.status != "retired"}
    seen: set[str] = set()
    groups = []
    for start in sorted(running):
        if start in seen:
            continue
        group, todo = [], [start]
        seen.add(start)
        while todo:
            current = todo.pop()
            group.append(current)
            for other in directory.zones[current].neighbours:
                if other in running and other not in seen:
                    seen.add(other)
                    todo.append(other)
        groups.append(sorted(group))
    return sorted(groups, key=lambda g: (-len(g), g))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("table")
    p.add_argument("--desk")
    p.add_argument("--file", type=Path, default=directory_module.ZONES)
    p = sub.add_parser("diff")
    p.add_argument("old", type=Path)
    p.add_argument("new", type=Path, nargs="?", default=directory_module.ZONES)
    p = sub.add_parser("lending")
    p.add_argument("--file", type=Path, default=directory_module.ZONES)
    args = parser.parse_args(argv)

    if args.command == "table":
        print(table(directory_module.load(args.file), args.desk))
        return 0
    if args.command == "diff":
        new = directory_module.load(args.new)
        lines = diff(directory_module.load(args.old), new)
        print("\n".join(lines) if lines else "no change")
        found = directory_module.problems(new)
        for problem in found:
            print(f"problem: {problem}")
        return 1 if found else 0
    groups = lending_groups(directory_module.load(args.file))
    for number, group in enumerate(groups, start=1):
        print(f"group {number} ({len(group)} zones): {', '.join(group)}")
    if len(groups) > 1:
        print(f"{len(groups)} groups: a zone can only borrow couriers from its own group")
    return 0


if __name__ == "__main__":
    sys.exit(main())
