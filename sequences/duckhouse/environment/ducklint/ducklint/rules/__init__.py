"""The rule families. Each module's check(ctx) returns findings; ctx is what every rule reads."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..config import Config
from ..manifest import Manifest, meta
from ..sqlast import Analysis

FAMILIES = {
    "H1": "Layers and naming (ADR 0001; hooks: ADR 0008)",
    "H2": "Vendor drops (ADR 0002)",
    "H3": "Grain and contracts (ADR 0003)",
    "H4": "Metric layer and consumers (ADR 0004)",
    "H5": "Month-end close (ADR 0005)",
}

RULES = {
    "H1-layer": "models live in their layer's folder and name; only staging reads sources, one each; models read layers below",
    "H1-legacy": "no model outside models/legacy reads a legacy model",
    "H1-python": "models are SQL",
    "H1-sql": "a model's SQL renders and parses",
    "H1-overrides": "dbt's and dbt-duckdb's macros and materializations are not overridden; no dispatch, no packages",
    "H1-snapshot": "no dbt snapshots: history is derived from dated drops",
    "H1-exemption": "every exemption carries an owner, a ticket and an expiry, and matches a finding",
    "H1-hook": "no on-run-start or on-run-end; model hooks only set or analyze (changes to stored rows ship as release steps)",
    "H2-root": "sources are files under the drop root (DH_DROPS_ROOT; the close under DH_CLOSE_ROOT)",
    "H2-text": "CSV is read as text, JSON lines as objects",
    "H2-columns": "every column a staging model reads is declared in its source with a kind",
    "H2-time": "a vendor time is converted only by to_utc_ts with its declared clock",
    "H2-sentinel": "a column with sentinels is used only inside clean_sentinel with its vendor and kind",
    "H2-meta": "every staging model selects dh_drop_meta()",
    "H2-wallclock": "no model reads the wall clock",
    "H3-grain": "every model declares meta.grain",
    "H3-test": "the declared grain has its dh_grain test, severity error, no where",
    "H3-contract": "finance marts and facts have an enforced contract with typed columns",
    "H3-incremental": "every incremental model sets on_schema_change",
    "H3-interval": "models with valid_from and valid_to carry dh_no_overlap",
    "H4-registry": "every mtr_ model has its registry entry and applies dh_metric_filters",
    "H4-metric": "a column named like a registered metric is read from the metric's model",
    "H4-exposure": "exposures read documented columns of their models; every mart is exposed or internal",
    "H5-close": "close files are read only by int_*__close models; every reader of a close is reconciled",
}


@dataclass
class Context:
    manifest: Manifest
    cfg: Config
    vars: dict
    analyses: dict = field(default_factory=dict)       # unique_id -> Analysis (full build)
    incremental: dict = field(default_factory=dict)    # unique_id -> Analysis (incremental branch)
    errors: dict = field(default_factory=dict)         # unique_id -> render or parse error

    def raw(self, node: dict) -> str:
        return node.get("raw_code", "")

    @staticmethod
    def yml(node: dict) -> str:
        path = node.get("patch_path") or ""
        return path.split("://", 1)[-1] if path else node.get("original_file_path", "")


def line_of(raw: str, pattern: str) -> int:
    rx = re.compile(pattern)
    for i, text in enumerate(raw.splitlines(), start=1):
        if rx.search(text):
            return i
    return 0


def grain(node: dict) -> list:
    g = meta(node).get("grain")
    return list(g) if isinstance(g, (list, tuple)) else []
