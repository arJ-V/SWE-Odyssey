"""ducklint.toml and the project variables ducklint reads (dbt_project.yml)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Exemption:
    rule: str
    obj: str
    ticket: str
    owner: str
    expires: str
    reason: str = ""

    def label(self) -> str:
        return f"{self.ticket}, until {self.expires}"


@dataclass
class Config:
    kinds: list[str]
    reader_columns: list[str]
    wall_clock: list[str]
    close_staging_prefix: str
    close_calendar: list[str]
    exemptions: list[Exemption] = field(default_factory=list)
    problems: list[tuple[int, str, str]] = field(default_factory=list)   # (index, label, what is missing)


def load(path: Path) -> Config:
    data = tomllib.loads(path.read_text()) if path.is_file() else {}
    h2, h5 = data.get("h2", {}), data.get("h5", {})
    cfg = Config(
        kinds=list(h2.get("kinds", [])),
        reader_columns=list(h2.get("reader_columns", [])),
        wall_clock=[w.lower() for w in h2.get("wall_clock", [])],
        close_staging_prefix=h5.get("close_staging_prefix", "stg_finance_close__"),
        close_calendar=list(h5.get("calendar", [])),
    )
    for i, entry in enumerate(data.get("exemptions", [])):
        ex = Exemption(rule=str(entry.get("rule", "")), obj=str(entry.get("object", "")),
                       ticket=str(entry.get("ticket", "")), owner=str(entry.get("owner", "")),
                       expires=str(entry.get("expires", "")), reason=str(entry.get("reason", "")))
        missing = [k for k in ("rule", "object", "owner", "ticket", "expires") if not getattr(ex, "obj" if k == "object" else k)]
        if missing:
            cfg.problems.append((i, f"{ex.ticket or '?'} ({ex.rule or '?'} {ex.obj or '?'})", ", ".join(missing)))
        cfg.exemptions.append(ex)
    return cfg


def project_file(project: Path) -> dict:
    return yaml.safe_load((project / "dbt_project.yml").read_text()) or {}
