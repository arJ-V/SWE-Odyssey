"""Findings and how ducklint prints them."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(order=True)
class Finding:
    rule: str
    path: str
    line: int = 0
    obj: str = ""
    message: str = ""
    # The model or source an exemption names (not printed).
    subject: str = field(default="", compare=False)
    waived_by: str = field(default="", compare=False)

    def text(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        head = f"{self.rule} {where}" + (f" {self.obj}" if self.obj else "")
        if self.waived_by:
            return f"WAIVED {head}: {self.message} ({self.waived_by})"
        return f"FAIL {head}: {self.message}"


def summary(families: int, models: int, sources: int, findings: list[Finding]) -> str:
    failed = sum(1 for f in findings if not f.waived_by)
    waived = sum(1 for f in findings if f.waived_by)
    return (f"ducklint: {families} rule families, {models} models, {sources} sources; "
            f"{failed} finding(s), {waived} waived")
