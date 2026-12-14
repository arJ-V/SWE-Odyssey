"""Missing values (ADR 0004).

Each feature version has one `missing_value_policy`, and it governs every path a value takes:

    zero      0 of the version's dtype (0, 0.0, false, "")
    null      no value (None, SQL NULL)
    constant  the version's `fill_value`, of its dtype, frozen when the version was published

Offline (training sets, parity) fills with sql_fill(), the serving SDK with fill(). Consumers read
values the SDK has already filled and never fill themselves.
"""

from __future__ import annotations

from featurely.registry import Version

ZERO = {"int": 0, "money": 0, "float64": 0.0, "bool": False, "string": ""}
POLICIES = ("zero", "null", "constant")


def typed(dtype: str, value):
    """`value` as a Python value of `dtype`."""
    if value is None:
        return None
    if dtype in ("int", "money"):
        return int(value)
    if dtype == "float64":
        return float(value)
    if dtype == "bool":
        return bool(value)
    return str(value)


def fill_value(version: Version):
    """What a missing value of `version` becomes."""
    if version.policy == "zero":
        return ZERO[version.dtype]
    if version.policy == "null":
        return None
    if version.policy == "constant":
        return typed(version.dtype, version.fill_value)
    raise ValueError(f"{version.ref}: unknown missing_value_policy {version.policy!r}")


def fill(version: Version, value):
    """`value`, or the policy's value when it is missing (None)."""
    return fill_value(version) if value is None else value


def sql_literal(version: Version, value) -> str:
    if value is None:
        return "NULL"
    if version.dtype == "string":
        return "'" + str(value).replace("'", "''") + "'"
    if version.dtype == "bool":
        return "TRUE" if value else "FALSE"
    return f"CAST({value!r} AS {version.sql_type})"


def sql_fill(version: Version, column: str) -> str:
    """A SQL expression: `column` (a value of `version`, NULL when missing) filled by its policy."""
    if version.policy == "null":
        return column
    return f"coalesce({column}, {sql_literal(version, fill_value(version))})"
