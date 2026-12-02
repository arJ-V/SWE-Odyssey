"""Cells: where a tenant's resources are placed. Each cell's settings are parameters under /tf/cells/<cell>/."""

from __future__ import annotations

from common import aws, config
from tenancy import names


class UnknownCell(ValueError):
    pass


def settings(cell: str) -> dict[str, str]:
    """The cell's settings by their last path element, e.g. {"visibility-timeout": "20", ...}."""
    if cell not in config.CELLS:
        raise UnknownCell(cell)
    path = names.cell_path(cell)
    found = {}
    for page in aws.client("ssm").get_paginator("get_parameters_by_path").paginate(Path=path, Recursive=True):
        for parameter in page["Parameters"]:
            found[parameter["Name"][len(path):]] = parameter["Value"]
    if not found:
        raise UnknownCell(f"cell {cell} has no settings under {path}")
    return found


def default_cell() -> str:
    return aws.client("ssm").get_parameter(Name=config.DEFAULT_CELL_PARAMETER)["Parameter"]["Value"]
