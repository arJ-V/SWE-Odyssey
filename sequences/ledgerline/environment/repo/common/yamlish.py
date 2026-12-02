"""Reader for the registry files in contracts/ (posting rules, currencies, the event catalog).

The Lambda runtime has no YAML library, and the registries must read the same in a function, in
the verify gate and on a laptop. So the registries are written in a small subset of YAML and
read with this module everywhere at run time:

    block mappings            key: value          (two-space indentation, any depth)
    block lists               - item              (items are scalars, flow collections or mappings)
    flow collections          {a: 1, b: [x, y]}   (on one line)
    scalars                   integers, decimals, true/false, null/~, plain or quoted strings
    comments                  from "#" at the start of a line or after a space

Not read: anchors and aliases, tags, multi-line strings (| and >), multi-line flow collections,
several documents in one file. loads() raises YamlishError naming the line.
"""

from __future__ import annotations

import re

_INT = re.compile(r"^[-+]?\d+$")
_FLOAT = re.compile(r"^[-+]?(\d+\.\d*|\.\d+)$")
_KEY = re.compile(r"^[A-Za-z0-9_.\-/]+$")


class YamlishError(ValueError):
    def __init__(self, line: int, message: str):
        super().__init__(f"line {line}: {message}")
        self.line = line


def loads(text: str):
    lines = _lines(text)
    if not lines:
        return None
    value, index = _block(lines, 0, lines[0][0])
    if index != len(lines):
        raise YamlishError(lines[index][2], "unexpected content (check the indentation)")
    return value


def _strip_comment(raw: str) -> str:
    quote = None
    for position, char in enumerate(raw):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#" and (position == 0 or raw[position - 1] in " \t"):
            return raw[:position]
    return raw


def _lines(text: str) -> list[tuple[int, str, int]]:
    out = []
    for number, raw in enumerate(text.splitlines(), 1):
        if raw.strip() in ("---", "..."):
            if out:
                raise YamlishError(number, "several documents in one file are not supported")
            continue
        body = _strip_comment(raw).rstrip()
        if not body.strip():
            continue
        if "\t" in body[:len(body) - len(body.lstrip())]:
            raise YamlishError(number, "tabs are not allowed in indentation")
        out.append((len(body) - len(body.lstrip(" ")), body.strip(), number))
    return out


def _is_item(text: str) -> bool:
    return text == "-" or text.startswith("- ")


def _key_split(text: str, number: int) -> tuple[str, str] | None:
    """Split 'key: rest' (or 'key:'); None when the text is not a mapping entry."""
    quote = None
    depth = 0
    for position, char in enumerate(text):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
        elif char == ":" and depth == 0 and (position + 1 == len(text) or text[position + 1] == " "):
            key = text[:position].strip()
            if len(key) >= 2 and key[0] == key[-1] and key[0] in "'\"":
                key = key[1:-1]
            elif not _KEY.match(key):
                raise YamlishError(number, f"unsupported mapping key {key!r}")
            elif _INT.match(key):
                key = int(key)
            return key, text[position + 1:].strip()
    return None


def _block(lines, index: int, indent: int):
    if _is_item(lines[index][1]):
        return _sequence(lines, index, indent)
    return _mapping(lines, index, indent)


def _mapping(lines, index: int, indent: int):
    out: dict = {}
    while index < len(lines):
        line_indent, text, number = lines[index]
        if line_indent < indent:
            break
        if line_indent > indent:
            raise YamlishError(number, "unexpected indentation")
        if _is_item(text):
            raise YamlishError(number, "list item where a mapping key was expected")
        split = _key_split(text, number)
        if split is None:
            raise YamlishError(number, f"expected 'key: value', found {text!r}")
        key, rest = split
        if key in out:
            raise YamlishError(number, f"duplicate key {key!r}")
        index += 1
        if rest:
            out[key] = _inline(rest, number)
        elif index < len(lines) and (lines[index][0] > indent or (lines[index][0] == indent and _is_item(lines[index][1]))):
            out[key], index = _block(lines, index, lines[index][0])
        else:
            out[key] = None
    return out, index


def _sequence(lines, index: int, indent: int):
    out: list = []
    while index < len(lines):
        line_indent, text, number = lines[index]
        if line_indent < indent or (line_indent == indent and not _is_item(text)):
            break
        if line_indent > indent:
            raise YamlishError(number, "unexpected indentation")
        rest = text[1:].strip()
        if not rest:
            index += 1
            if index < len(lines) and lines[index][0] > indent:
                value, index = _block(lines, index, lines[index][0])
                out.append(value)
            else:
                out.append(None)
        elif _is_item(rest):
            raise YamlishError(number, "a list written on the dash line of another list is not supported")
        elif rest[0] not in "{['\"" and _key_split(rest, number) is not None:
            # "- key: value": a mapping whose first entry starts on the dash line.
            column = indent + len(text) - len(rest)
            lines[index] = (column, rest, number)
            value, index = _mapping(lines, index, column)
            out.append(value)
        else:
            out.append(_inline(rest, number))
            index += 1
    return out, index


def _inline(text: str, number: int):
    if text[0] in "|>&*!":
        raise YamlishError(number, f"unsupported YAML syntax {text[0]!r}")
    if text[0] in "{[":
        value, position = _flow(text, 0, number)
        if text[position:].strip():
            raise YamlishError(number, "unexpected text after a flow collection")
        return value
    return _scalar(text, number)


def _flow(text: str, position: int, number: int):
    opener = text[position]
    closer = "}" if opener == "{" else "]"
    out = {} if opener == "{" else []
    position += 1
    while True:
        position = _skip(text, position)
        if position >= len(text):
            raise YamlishError(number, f"flow collection is not closed with {closer!r} on the same line")
        if text[position] == closer:
            return out, position + 1
        if opener == "{":
            end = position
            while end < len(text) and text[end] not in ":,}":
                end += 1
            if end >= len(text) or text[end] != ":":
                raise YamlishError(number, "expected 'key: value' inside { }")
            key = text[position:end].strip()
            key = int(key) if _INT.match(key) else key.strip("'\"")
            value, position = _flow_value(text, end + 1, number, ",}")
            if key in out:
                raise YamlishError(number, f"duplicate key {key!r}")
            out[key] = value
        else:
            value, position = _flow_value(text, position, number, ",]")
            out.append(value)
        position = _skip(text, position)
        if position < len(text) and text[position] == ",":
            position += 1


def _skip(text: str, position: int) -> int:
    while position < len(text) and text[position] == " ":
        position += 1
    return position


def _flow_value(text: str, position: int, number: int, stops: str):
    position = _skip(text, position)
    if position >= len(text):
        raise YamlishError(number, "value missing in a flow collection")
    if text[position] in "{[":
        return _flow(text, position, number)
    if text[position] in "'\"":
        end = text.find(text[position], position + 1)
        if end < 0:
            raise YamlishError(number, "unterminated quoted string")
        return text[position + 1:end], end + 1
    end = position
    while end < len(text) and text[end] not in stops:
        end += 1
    return _scalar(text[position:end].strip(), number), end


def _scalar(text: str, number: int):
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    if text[0] in "'\"":
        raise YamlishError(number, "unterminated quoted string")
    if text in ("null", "~"):
        return None
    if text == "true":
        return True
    if text == "false":
        return False
    if _INT.match(text):
        return int(text)
    if _FLOAT.match(text):
        return float(text)
    return text
