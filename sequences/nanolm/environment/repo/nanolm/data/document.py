"""A document as prep sees it, between its raw record and its tokens."""

from __future__ import annotations

import dataclasses


@dataclasses.dataclass
class Turn:
    role: str            # user | assistant | system
    text: str


@dataclasses.dataclass
class Doc:
    key: str
    text: str
    meta: dict = dataclasses.field(default_factory=dict)
    turns: list[Turn] | None = None          # dialogs only

    @property
    def is_dialog(self) -> bool:
        return self.turns is not None
