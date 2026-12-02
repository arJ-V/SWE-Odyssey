"""A very small template language, because the Lambda runtime ships no template engine.

    {{name}}     replaced by the value of `name` from the context (already escaped by the caller)
    {{> name}}   replaced by the rendered block `name` from the context, with its line

A block that renders to nothing takes its whole line with it, so optional blocks leave no gap.
"""

import re
from pathlib import Path

from common import text

ROOT = Path(__file__).resolve().parent / "templates"
_BLOCK_LINE = re.compile(r"^[ \t]*\{\{> ([a-z_]+)\}\}[ \t]*\n", re.MULTILINE)
_VALUE = re.compile(r"\{\{([a-z_]+)\}\}")
_cache = {}

escape = text.escape


def load(name):
    if name not in _cache:
        _cache[name] = (ROOT / name).read_text(encoding="utf-8")
    return _cache[name]


def render(name, context):
    shell = _VALUE.sub(lambda match: str(context[match.group(1)]), load(name))
    return _BLOCK_LINE.sub(lambda match: context[match.group(1)], shell)
