"""The import file formats the importer reads, by the manifest's format_version.

Each entry mirrors a contract in contracts/imports/v<N>.json: the required columns, in order,
and the optional columns that may follow them.
"""

FORMATS = {
    1: {"columns": ("sku", "region", "price", "effective_at"), "optional": ("list_price",)},
}


def known(version) -> bool:
    return version in FORMATS


def header_problem(version, header: list[str] | None) -> str | None:
    """What is wrong with a file's header for this format, or None."""
    layout = FORMATS[version]
    header = list(header or [])
    required = list(layout["columns"])
    if header[:len(required)] != required:
        return f"expected the columns {','.join(required)}"
    extra = [name for name in header[len(required):] if name not in layout["optional"]]
    if extra:
        return f"unknown column(s) {','.join(extra)}"
    return None
