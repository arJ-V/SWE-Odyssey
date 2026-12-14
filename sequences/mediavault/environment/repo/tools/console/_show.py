"""How the console's commands print: tables for lists, JSON for records, sizes people can read."""

from __future__ import annotations

import datetime
import json
import sys

UNITS = ("B", "KiB", "MiB", "GiB", "TiB", "PiB")


def size(value) -> str:
    """1536 -> '1.5 KiB'. None (not known) prints as '-'."""
    if value is None:
        return "-"
    amount, unit = float(value), 0
    while amount >= 1024 and unit < len(UNITS) - 1:
        amount, unit = amount / 1024, unit + 1
    return f"{int(amount)} {UNITS[unit]}" if unit == 0 else f"{amount:.1f} {UNITS[unit]}"


def parse_size(text: str) -> int:
    """'512MiB', '8 GiB', '1048576' -> bytes. Binary units only, so a quota never rounds."""
    cleaned = text.strip().replace(" ", "")
    for power, unit in reversed(list(enumerate(UNITS))):
        if unit != "B" and cleaned.endswith(unit):
            number = cleaned[: -len(unit)]
            break
    else:
        power, number = 0, cleaned[:-1] if cleaned.endswith("B") else cleaned
    try:
        amount = float(number)
    except ValueError as exc:
        raise ValueError(f"not a size: {text!r} (bytes, or a number with KiB, MiB, GiB, TiB)") from exc
    total = amount * (1024 ** power)
    if total != int(total) or total <= 0:
        raise ValueError(f"not a whole, positive number of bytes: {text!r}")
    return int(total)


def when(epoch) -> str:
    if epoch is None:
        return "-"
    return datetime.datetime.fromtimestamp(int(epoch), tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


def as_json(value) -> None:
    print(json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False))


def table(rows: list[dict], columns: list[tuple[str, str]], *, out=None) -> None:
    """Print rows under headers; columns are (header, field). Values are shown with str()."""
    out = out or sys.stdout
    cells = [[("-" if row.get(field) is None else str(row.get(field))) for _, field in columns] for row in rows]
    widths = [max([len(header)] + [len(line[i]) for line in cells]) for i, (header, _) in enumerate(columns)]
    print("  ".join(header.ljust(widths[i]) for i, (header, _) in enumerate(columns)).rstrip(), file=out)
    for line in cells:
        print("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(line)).rstrip(), file=out)


def side(recorded: dict) -> str:
    """One side of a change in the audit trail, as the history commands print it."""
    if recorded.get("absent"):
        return "(absent)"
    value = recorded.get("value")
    return value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False)


def entries(found: list[dict], *, out=None) -> None:
    """Audit entries, newest first: when, who, what, why, and each change's before and after."""
    out = out or sys.stdout
    if not found:
        print("no entries", file=out)
        return
    for entry in found:
        subject = f" {entry['subject']}" if entry.get("subject") else ""
        print(f"{when(entry['at'])}  {entry['operator']}  {entry['action']}{subject}", file=out)
        print(f"    why: {entry['reason']}", file=out)
        for change in entry.get("changes", []):
            print(f"    {change['path']}: {side(change['before'])} -> {side(change['after'])}", file=out)
        for name, value in sorted((entry.get("details") or {}).items()):
            print(f"    {name}: {value}", file=out)
