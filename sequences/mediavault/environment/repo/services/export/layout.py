"""Where an export's objects are, in the export bucket.

    exports/<tenant>/<export_id>/
        status.json                                      what the export is doing or did (operator.py)
        manifest.json                                    written last: an export is complete when it exists
        assets/part-0000.jsonl                           one line per exported asset, with its files
        tenants/<tenant>/assets/<asset>/<kind>/<file>    each file, at its path in the key grammar
        .work/page-0000.json                             the asset ids of one page, until the export is sealed

An export is handed to the customer as its root. The files keep the path the key grammar gives
them everywhere (docs/adr/0002-key-grammar.md): a customer who moves to another system, or comes
back, finds an asset's files under one prefix, named the same way as in the platform. The path of a
file is taken from the record's key with `common/keys.py` and built again with it, never edited as
text, and a key the grammar does not read stops the export rather than being copied somewhere else.

The other names are the export's own (an export is not an asset), and this module is the one place
they are made.
"""

from __future__ import annotations

import re
import secrets
import time

from common import keys

BUCKET = "mv-exports"
TOP = "exports"
PARTS = "assets"
WORK = ".work"
_ID = re.compile(r"^exp-\d{8}T\d{6}Z-[0-9a-f]{6}$")
_TENANT = re.compile(r"^t-[a-z0-9-]{1,60}$")


class BadName(ValueError):
    """A tenant id, export id or key that cannot name anything in an export."""


def new_export_id(at: float | None = None) -> str:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(time.time() if at is None else at))
    return f"exp-{stamp}-{secrets.token_hex(3)}"


def check(tenant_id: str, export_id: str | None = None) -> None:
    if not isinstance(tenant_id, str) or not _TENANT.match(tenant_id):
        raise BadName(f"not a tenant id: {tenant_id!r}")
    if export_id is not None and (not isinstance(export_id, str) or not _ID.match(export_id)):
        raise BadName(f"not an export id: {export_id!r}")


def tenant_root(tenant_id: str) -> str:
    check(tenant_id)
    return "/".join((TOP, tenant_id, ""))


def root(tenant_id: str, export_id: str) -> str:
    check(tenant_id, export_id)
    return "/".join((TOP, tenant_id, export_id, ""))


def export_of(root_name: str) -> str:
    """The export id of a root returned by root()."""
    return root_name.rstrip("/").rsplit("/", 1)[-1]


def manifest(base: str) -> str:
    return base + "manifest.json"


def status(base: str) -> str:
    return base + "status.json"


def part(page: int) -> str:
    """A part's path relative to the export's root (as the manifest lists it)."""
    return "/".join((PARTS, f"part-{page:04d}.jsonl"))


def parts(base: str) -> str:
    return base + PARTS + "/"


def page(base: str, number: int) -> str:
    return base + "/".join((WORK, f"page-{number:04d}.json"))


def work(base: str) -> str:
    return base + WORK + "/"


def file_path(record_key: str, tenant_id: str) -> str:
    """The path (relative to the export's root) of the file a record names with this key."""
    try:
        parsed = keys.parse(record_key)
    except keys.BadKey as exc:
        raise BadName(f"the record names a key outside the grammar: {record_key!r}") from exc
    if parsed.tenant_id != tenant_id:
        raise BadName(f"the record names another tenant's key: {record_key!r}")
    # The grammar's general form, for the original's kind as for a rendition's: the path is the
    # record's key taken apart and made again, whatever file name the record's key carries.
    return keys.rendition_key(parsed.tenant_id, parsed.asset_id, parsed.kind, parsed.filename)
