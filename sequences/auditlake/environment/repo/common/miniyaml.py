"""A reader for the YAML subset used by the registries in taxonomy/ and policy/.

Functions run without PyYAML, so the registries are kept to what this reader understands:

    key: value                  strings, integers, true/false, null
    key: [a, b, c]              a list on one line
    key:                        a nested mapping (indented by spaces)
      inner: value
    key:                        a list, one item per line
      - a
      - b
    # comment                   whole-line and trailing comments

Strings may be quoted with single or double quotes; a quoted string is taken literally. Anything
else (anchors, multi-line strings, lists of mappings, tabs) is an error, so that a file that
loads here means the same to every function.
"""

from __future__ import annotations

from pathlib import Path


class YamlError(ValueError):
    pass


def _strip_comment(line: str) -> str:
    quote = None
    for i, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
    return line


def _scalar(text: str):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    if text in ("true", "True"):
        return True
    if text in ("false", "False"):
        return False
    if text in ("null", "~", ""):
        return None
    try:
        return int(text)
    except ValueError:
        pass
    if any(char in text for char in "{}&*|>") or text.startswith(("[", "- ")):
        raise YamlError(f"unsupported value: {text!r}")
    return text


def _split_flow(text: str) -> list[str]:
    items, current, quote = [], "", None
    for char in text:
        if quote:
            current += char
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
            current += char
        elif char == ",":
            items.append(current)
            current = ""
        else:
            current += char
    if current.strip():
        items.append(current)
    return items


def _value(text: str):
    text = text.strip()
    if text.startswith("["):
        if not text.endswith("]"):
            raise YamlError(f"unterminated list: {text!r}")
        return [_scalar(item) for item in _split_flow(text[1:-1])]
    return _scalar(text)


def loads(text: str):
    lines = []
    for number, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw[:len(raw) - len(raw.lstrip())]:
            raise YamlError(f"line {number}: tab in indentation")
        line = _strip_comment(raw).rstrip()
        if line.strip():
            lines.append((len(line) - len(line.lstrip(" ")), line.strip(), number))
    value, rest = _block(lines, 0)
    if rest:
        raise YamlError(f"line {rest[0][2]}: unexpected indentation")
    return value


def _block(lines: list, indent: int):
    if not lines:
        return None, lines
    if lines[0][1].startswith("- ") or lines[0][1] == "-":
        items = []
        while lines and lines[0][0] == indent and lines[0][1].startswith("-"):
            _, content, number = lines[0]
            item = content[1:].strip()
            if not item or (":" in item and not item.startswith(("'", '"'))):
                raise YamlError(f"line {number}: only plain values are allowed in a list")
            items.append(_scalar(item))
            lines = lines[1:]
        return items, lines
    mapping: dict = {}
    while lines and lines[0][0] == indent:
        _, content, number = lines[0]
        if ":" not in content:
            raise YamlError(f"line {number}: expected `key: value`")
        key, _, rest = content.partition(":")
        key = _scalar(key)
        if not isinstance(key, (str, int)) or key in mapping:
            raise YamlError(f"line {number}: bad or repeated key {key!r}")
        lines = lines[1:]
        if rest.strip():
            mapping[key] = _value(rest)
        elif lines and lines[0][0] > indent:
            mapping[key], lines = _block(lines, lines[0][0])
        else:
            mapping[key] = None
    if lines and lines[0][0] > indent:
        raise YamlError(f"line {lines[0][2]}: unexpected indentation")
    return mapping, lines


def load(path: Path | str):
    try:
        return loads(Path(path).read_text(encoding="utf-8"))
    except YamlError as exc:
        raise YamlError(f"{path}: {exc}") from None
