"""A small YAML reader for the repository's own configuration files.

Lambda packages carry no third-party code, so functions cannot import PyYAML. This module reads
the subset of YAML that our registries use and nothing else:

  - block mappings and block sequences nested by indentation (spaces only)
  - `key: value`, `key:` followed by an indented block, `- item`, `- key: value`
  - flow lists and flow mappings on one line: `[a, b]`, `{a: 1, b: [x, y]}`
  - scalars: integers, decimals, true/false, null/~, single- or double-quoted strings, plain strings
  - `#` comments

Anything else (multi-line strings, anchors, tags, several documents) raises YamlError with the
line number. `gridctl verify` checks that every packaged .yaml file reads the same here and in a
full YAML parser, so a file that passes the gate means the same thing in a function as on a laptop.
"""

from __future__ import annotations

import re
from pathlib import Path

_INT = re.compile(r"^[-+]?[0-9]+$")
_FLOAT = re.compile(r"^[-+]?([0-9]+\.[0-9]*|\.[0-9]+)([eE][-+]?[0-9]+)?$")


class YamlError(ValueError):
    pass


def load_file(path) -> object:
    return loads(Path(path).read_text(encoding="utf-8"))


def loads(text: str) -> object:
    lines = []
    for number, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise YamlError(f"line {number}: tab in indentation")
        body = _strip_comment(raw).rstrip()
        if not body.strip():
            continue
        if body.strip() in ("---", "..."):
            raise YamlError(f"line {number}: document markers are not supported")
        lines.append((number, len(body) - len(body.lstrip(" ")), body.strip()))
    if not lines:
        return None
    value, index = _block(lines, 0, lines[0][1])
    if index != len(lines):
        raise YamlError(f"line {lines[index][0]}: unexpected indentation")
    return value


def _strip_comment(line: str) -> str:
    quote = None
    for position, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#" and (position == 0 or line[position - 1] in " \t"):
            return line[:position]
    return line


def _block(lines, index, indent):
    number, _, text = lines[index]
    if text == "-" or text.startswith("- "):
        return _sequence(lines, index, indent)
    if _split_key(text, number) is None:
        if index + 1 < len(lines) and lines[index + 1][1] > indent:
            raise YamlError(f"line {number}: multi-line scalars are not supported")
        return _scalar(text, number), index + 1
    return _mapping(lines, index, indent)


def _mapping(lines, index, indent, first: tuple | None = None):
    result: dict = {}
    while index < len(lines) or first:
        if first:
            number, text = first
            first = None
        else:
            number, line_indent, text = lines[index]
            if line_indent < indent:
                break
            if line_indent > indent:
                raise YamlError(f"line {number}: unexpected indentation")
            if text == "-" or text.startswith("- "):
                break
            index += 1
        split = _split_key(text, number)
        if split is None:
            raise YamlError(f"line {number}: expected `key: value`")
        key, rest = split
        if key in result:
            raise YamlError(f"line {number}: duplicate key {key!r}")
        if rest:
            result[key] = _scalar(rest, number)
        elif index < len(lines) and (lines[index][1] > indent or
                                     (lines[index][1] == indent and lines[index][2].startswith("-"))):
            result[key], index = _block(lines, index, lines[index][1])
        else:
            result[key] = None
    return result, index


def _sequence(lines, index, indent):
    result: list = []
    while index < len(lines):
        number, line_indent, text = lines[index]
        if line_indent != indent or not (text == "-" or text.startswith("- ")):
            if line_indent > indent:
                raise YamlError(f"line {number}: unexpected indentation")
            break
        rest = text[1:].strip()
        index += 1
        if not rest:
            if index < len(lines) and lines[index][1] > indent:
                value, index = _block(lines, index, lines[index][1])
            else:
                value = None
        elif _split_key(rest, number) is not None and not rest.startswith(("[", "{", "'", '"')):
            inner = indent + (len(text) - len(rest))
            value, index = _mapping(lines, index, inner, first=(number, rest))
        else:
            value = _scalar(rest, number)
        result.append(value)
    return result, index


def _split_key(text: str, number: int):
    """(key, rest) when `text` is a mapping entry, else None."""
    if text.startswith(("[", "{")):
        return None
    if text[0] in "'\"":
        end = text.find(text[0], 1)
        if end < 0:
            raise YamlError(f"line {number}: unterminated quote")
        after = text[end + 1:].lstrip()
        if not after.startswith(":"):
            return None
        return text[1:end], after[1:].strip()
    quote = None
    for position, char in enumerate(text):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == ":" and (position + 1 == len(text) or text[position + 1] == " "):
            return _plain(text[:position].strip()), text[position + 1:].strip()
    return None


def _scalar(text: str, number: int):
    text = text.strip()
    if text[0] in "|>&*!":
        raise YamlError(f"line {number}: unsupported YAML syntax {text[0]!r}")
    if text[0] in "[{":
        value, position = _flow(text, 0, number)
        if text[position:].strip():
            raise YamlError(f"line {number}: unexpected text after the closing bracket")
        return value
    if text[0] in "'\"":
        if len(text) < 2 or text[-1] != text[0] or text[0] in text[1:-1]:
            raise YamlError(f"line {number}: unsupported quoting")
        if "\\" in text and text[0] == '"':
            raise YamlError(f"line {number}: escapes in double quotes are not supported")
        return text[1:-1]
    return _plain(text)


def _plain(text: str):
    lowered = text.lower()
    if lowered in ("null", "~", ""):
        return None
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if _INT.match(text):
        return int(text)
    if _FLOAT.match(text):
        return float(text)
    return text


def _flow(text: str, position: int, number: int):
    """Parse the flow value that starts at text[position]; return (value, position after it)."""
    position = _skip(text, position)
    if position >= len(text):
        raise YamlError(f"line {number}: unterminated flow collection")
    opener = text[position]
    if opener == "[":
        items: list = []
        position = _skip(text, position + 1)
        while True:
            if position >= len(text):
                raise YamlError(f"line {number}: unterminated [")
            if text[position] == "]":
                return items, position + 1
            value, position = _flow(text, position, number)
            items.append(value)
            position = _skip(text, position)
            if position < len(text) and text[position] == ",":
                position = _skip(text, position + 1)
            elif position >= len(text) or text[position] != "]":
                raise YamlError(f"line {number}: expected , or ]")
    if opener == "{":
        result: dict = {}
        position = _skip(text, position + 1)
        while True:
            if position >= len(text):
                raise YamlError(f"line {number}: unterminated {{")
            if text[position] == "}":
                return result, position + 1
            key, position = _flow_scalar(text, position, number, key=True)
            position = _skip(text, position)
            if position >= len(text) or text[position] != ":":
                raise YamlError(f"line {number}: expected `key: value` in a flow mapping")
            position = _skip(text, position + 1)
            if position < len(text) and text[position] in ",}":
                value = None
            else:
                value, position = _flow(text, position, number)
            if key in result:
                raise YamlError(f"line {number}: duplicate key {key!r}")
            result[key] = value
            position = _skip(text, position)
            if position < len(text) and text[position] == ",":
                position = _skip(text, position + 1)
            elif position >= len(text) or text[position] != "}":
                raise YamlError(f"line {number}: expected , or }}")
    return _flow_scalar(text, position, number, key=False)


def _skip(text: str, position: int) -> int:
    while position < len(text) and text[position] == " ":
        position += 1
    return position


def _flow_scalar(text: str, position: int, number: int, *, key: bool):
    if text[position] in "'\"":
        end = text.find(text[position], position + 1)
        if end < 0:
            raise YamlError(f"line {number}: unterminated quote")
        return text[position + 1:end], end + 1
    start = position
    while position < len(text) and text[position] not in ",]}":
        if key and text[position] == ":" and (position + 1 >= len(text) or text[position + 1] in " ,}[{"):
            break
        position += 1
    token = text[start:position].strip()
    if not token:
        raise YamlError(f"line {number}: empty value in a flow collection")
    return _plain(token), position
