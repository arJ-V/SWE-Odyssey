"""The portal names no rendition kind and writes nothing.

The portal knows kinds only through profiles/ (docs/adr/0001-rendition-profiles.md,
docs/portal-api.md "Changing the portal"). A kind's name or its catalog field written into the
portal's code is a second list of kinds that will be wrong the day a kind is added or retired, so
these tests read the function's source for one. They read every profile in the repository, and the
retired kinds when there are any, so a kind added later is covered without a change here.

The function also never calls a write: it is a reader, and features that write are added as routes of
their own functions (deploy/components/portal_api.py).
"""

from __future__ import annotations

import io
import re
import tokenize
import unittest

from common import profiles
from tests.portal import portal_env

SOURCES = sorted((portal_env.REPO / "services" / "portal").glob("*.py"))
WRITES = ("put_item", "update_item", "delete_item", "batch_write_item", "transact_write_items", "execute_statement",
          "put_object", "delete_object", "copy_object", "delete_objects", "start_execution", "send_message", "invoke")


def strings(path) -> list[tuple[int, str]]:
    """Every string literal of a module except docstrings, with its line."""
    found = []
    previous = None
    for token in tokenize.generate_tokens(io.StringIO(path.read_text()).readline):
        if token.type == tokenize.STRING:
            docstring = previous in (None, tokenize.INDENT, tokenize.NEWLINE, tokenize.DEDENT)
            if not docstring:
                found.append((token.start[0], token.string))
        if token.type not in (tokenize.NL, tokenize.COMMENT):
            previous = token.type
    return found


def names_of_kinds() -> set[str]:
    names = set()
    for kind, profile in profiles.load_all().items():
        names |= {kind, profile["catalog_field"], profile.get("handler") or ""}
    retired = profiles.DIRECTORY / "retired.yaml"
    if retired.is_file():
        listed = profiles.parse(retired.read_text()).get("retired") or []
        names |= set(listed if isinstance(listed, list) else [listed])
    return {name for name in names if name}


class NoKindNames(unittest.TestCase):
    def test_the_sources_are_found(self):
        self.assertGreater(len(SOURCES), 10)
        self.assertTrue(names_of_kinds())

    def test_no_string_in_the_portal_names_a_kind(self):
        kinds = names_of_kinds()
        for path in SOURCES:
            for line, text in strings(path):
                for name in kinds:
                    if re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", text):
                        self.fail(f"services/portal/{path.name}:{line} names the kind or field {name!r}: "
                                  "read it from the profiles (registry.py) instead")

    def test_no_identifier_is_named_after_a_kind(self):
        kinds = names_of_kinds()
        for path in SOURCES:
            for token in tokenize.generate_tokens(io.StringIO(path.read_text()).readline):
                if token.type == tokenize.NAME and token.string in kinds:
                    self.fail(f"services/portal/{path.name}:{token.start[0]} uses {token.string!r} as a name")


class ReadsOnly(unittest.TestCase):
    def test_the_function_calls_no_write(self):
        for path in SOURCES:
            source = path.read_text()
            for call in WRITES:
                self.assertNotRegex(source, rf"\.{call}\(", f"services/portal/{path.name} calls {call}")

    def test_the_function_imports_no_common_module_that_writes_for_it(self):
        allowed = {"assets", "aws", "config", "ddb", "http", "keys", "profiles", "tenants"}
        for path in SOURCES:
            for line in path.read_text().splitlines():
                match = re.match(r"from common import (.+)", line)
                if match:
                    imported = {name.strip() for name in match.group(1).split(",")}
                    self.assertTrue(imported <= allowed, f"services/portal/{path.name}: {imported - allowed}")


if __name__ == "__main__":
    unittest.main()
