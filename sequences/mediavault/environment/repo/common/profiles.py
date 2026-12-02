"""Rendition profiles: the files in profiles/, one per rendition kind.

Functions run without a YAML library, so profile files keep to a small subset that parse()
below reads: one `key: value` per line, values that are plain or quoted scalars, inline lists
(`[video, image]`) or inline maps (`{max_bytes: 4096}`). See docs/adr/0001-rendition-profiles.md.
"""

from __future__ import annotations

from pathlib import Path

DIRECTORY = Path(__file__).resolve().parents[1] / "profiles"
REQUIRED = ("handler", "catalog_field", "content_type", "retention")
# Files in profiles/ that are not a profile of one kind.
RESERVED = ("retired",)


class ProfileError(ValueError):
    pass


def _scalar(text: str):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    if text in ("true", "false"):
        return text == "true"
    if text in ("null", "~", ""):
        return None
    try:
        return int(text)
    except ValueError:
        return text


def _split(text: str) -> list[str]:
    return [part for part in (p.strip() for p in text.split(",")) if part]


def _value(text: str):
    text = text.strip()
    if text.startswith("[") and text.endswith("]"):
        return [_scalar(part) for part in _split(text[1:-1])]
    if text.startswith("{") and text.endswith("}"):
        pairs = (part.split(":", 1) for part in _split(text[1:-1]))
        return {name.strip(): _scalar(value) for name, value in pairs}
    return _scalar(text)


def parse(text: str) -> dict:
    document: dict = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split(" #", 1)[0].rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0] in " \t-" or ":" not in line:
            raise ProfileError(f"line {number}: only `key: value` lines are supported")
        name, value = line.split(":", 1)
        document[name.strip()] = _value(value)
    return document


def load_all(directory: Path | None = None) -> dict[str, dict]:
    """Every profile, by kind."""
    profiles = {}
    for path in sorted((directory or DIRECTORY).glob("*.yaml")):
        if path.stem in RESERVED:
            continue
        document = parse(path.read_text())
        document.setdefault("kind", path.stem)
        profiles[document["kind"]] = document
    return profiles


def get(kind: str) -> dict | None:
    return load_all().get(kind)


def applicable(media_type: str) -> list[dict]:
    """The profiles that apply to an asset of this media type, in kind order."""
    return [p for _, p in sorted(load_all().items()) if media_type in (p.get("applies_to") or [])]
