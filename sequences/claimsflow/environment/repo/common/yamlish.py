"""Loader for the model/ and rules/ YAML files that works inside a Lambda (no PyYAML there).

It reads the subset of YAML those files are written in:

    key: scalar                  strings, integers, decimals, true/false, null
    key: [a, b, c]               a list of scalars on one line
    key:                         a nested mapping, indented by two spaces
      inner: value
    key:                         a list of scalars, one per line
      - item

Comments start with `#`. Anything else (anchors, multi-line strings, mappings inside lists,
`{...}` on one line) is refused with a ValueError naming the line. `claimctl verify` checks that
every file in model/ and rules/ loads here to the same value as with a full YAML parser.
"""

from __future__ import annotations

from pathlib import Path


def _scalar(text: str):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    low = text.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "~", ""):
        return None
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _strip_comment(line: str) -> str:
    quote = None
    for i, ch in enumerate(line):
        if ch in "'\"":
            quote = None if quote == ch else (quote or ch)
        elif ch == "#" and quote is None and (i == 0 or line[i - 1].isspace()):
            return line[:i]
    return line


def loads(text: str):
    lines = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw).rstrip()
        if not line.strip():
            continue
        if "\t" in line[:len(line) - len(line.lstrip())]:
            raise ValueError(f"line {number}: tab in indentation")
        lines.append((number, len(line) - len(line.lstrip(" ")), line.strip()))
    value, rest = _block(lines, 0, lines[0][1] if lines else 0)
    if rest != len(lines):
        raise ValueError(f"line {lines[rest][0]}: unexpected indentation")
    return value


def _block(lines, start, indent):
    if start >= len(lines):
        return None, start
    if lines[start][2].startswith("- "):
        items, i = [], start
        while i < len(lines) and lines[i][1] == indent and lines[i][2].startswith("- "):
            body = lines[i][2][2:].strip()
            if ": " in body or body.endswith(":") or body[:1] in "[{":
                raise ValueError(f"line {lines[i][0]}: only plain values are supported in a list")
            items.append(_scalar(body))
            i += 1
        return items, i
    mapping, i = {}, start
    while i < len(lines) and lines[i][1] == indent:
        number, _, body = lines[i]
        if body.startswith("- ") or ":" not in body:
            raise ValueError(f"line {number}: expected `key: value`")
        key, _, rest = body.partition(":")
        key, rest = _scalar(key), rest.strip()
        if key in mapping:
            raise ValueError(f"line {number}: duplicate key {key!r}")
        if rest == "":
            if i + 1 < len(lines) and lines[i + 1][1] > indent:
                mapping[key], i = _block(lines, i + 1, lines[i + 1][1])
            else:
                mapping[key], i = None, i + 1
            continue
        if rest[0] == "[":
            if not rest.endswith("]"):
                raise ValueError(f"line {number}: a list must close on the same line")
            inner = rest[1:-1].strip()
            mapping[key] = [_scalar(part) for part in inner.split(",")] if inner else []
        elif rest[0] in "{&*|>!":
            raise ValueError(f"line {number}: unsupported YAML syntax {rest[0]!r}")
        else:
            mapping[key] = _scalar(rest)
        i += 1
    return mapping, i


def load(path: str | Path):
    return loads(Path(path).read_text())
