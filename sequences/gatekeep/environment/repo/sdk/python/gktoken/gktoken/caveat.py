"""Caveats: what a child narrows (ADR 0002, "Children").

A caveat names any of ``scopes`` (the child's scopes), ``expires_in`` (its lifetime, whole
seconds), ``prefix`` (a canonical path it is limited to, by whole segments) and ``label`` (who it
is for: the gateway records it, and it shows as the child's subject). What a caveat leaves out the
child keeps from its parent: :meth:`Caveat.to_request` writes the parent's scopes and prefix into
the request, because the child endpoint takes a full request and would otherwise mint a child
without them.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Union

from .errors import CaveatInvalid
from .token import TokenInfo

FIELDS = ("scopes", "expires_in", "prefix", "label")

LABEL_MAX = 64


def check_prefix(prefix: Any) -> str:
    """A canonical path (ADR 0004): absolute, no empty, ``.`` or ``..`` segment, no
    percent-encoding, query or fragment."""
    if not isinstance(prefix, str) or not prefix.startswith("/"):
        raise CaveatInvalid("prefix is not an absolute path")
    if any(c in prefix for c in "%?#"):
        raise CaveatInvalid("prefix is not a canonical path (no percent-encoding, query or fragment)")
    if prefix != "/":
        for seg in prefix[1:].split("/"):
            if seg in ("", ".", ".."):
                raise CaveatInvalid("prefix is not a canonical path (empty or dot segment)")
    return prefix


def check_label(label: Any) -> str:
    if not isinstance(label, str) or not label:
        raise CaveatInvalid("label is not a non-empty string")
    if len(label) > LABEL_MAX:
        raise CaveatInvalid(f"label is longer than {LABEL_MAX} characters")
    if any(not (0x21 <= ord(c) <= 0x7E) for c in label):
        raise CaveatInvalid("label has a space or a character that is not printable ASCII")
    return label


@dataclass(frozen=True)
class Caveat:
    scopes: Optional[List[str]] = None
    expires_in: Optional[int] = None
    prefix: Optional[str] = None
    label: Optional[str] = None

    def __post_init__(self) -> None:
        if self.scopes is not None:
            if not isinstance(self.scopes, (list, tuple)) or not all(isinstance(s, str) and s for s in self.scopes):
                raise CaveatInvalid("scopes is not a list of scope names")
            object.__setattr__(self, "scopes", list(self.scopes))
        if self.expires_in is not None:
            if isinstance(self.expires_in, bool) or not isinstance(self.expires_in, int):
                raise CaveatInvalid("expires_in is not whole seconds")
            if self.expires_in <= 0:
                raise CaveatInvalid("expires_in is not positive")
        if self.prefix is not None:
            check_prefix(self.prefix)
        if self.label is not None:
            check_label(self.label)

    @classmethod
    def of(cls, value: Union["Caveat", Mapping[str, Any]]) -> "Caveat":
        """A caveat from a :class:`Caveat` or a mapping with the caveat's fields (no others)."""
        if isinstance(value, Caveat):
            return value
        if not isinstance(value, Mapping):
            raise CaveatInvalid("a caveat is a Caveat or a mapping")
        unknown = sorted(set(value) - set(FIELDS))
        if unknown:
            raise CaveatInvalid(f"unknown caveat field(s) {', '.join(map(str, unknown))}; a caveat has {', '.join(FIELDS)}")
        return cls(**{k: value[k] for k in FIELDS if k in value})

    def as_dict(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in FIELDS if getattr(self, k) is not None}

    def to_request(self, parent: TokenInfo) -> Dict[str, Any]:
        """The body of ``POST /v1/tokens/child`` for a child of ``parent``."""
        body: Dict[str, Any] = {"scopes": list(self.scopes) if self.scopes is not None else list(parent.scopes)}
        if self.expires_in is not None:
            body["expires_in_s"] = self.expires_in
        prefix = self.prefix if self.prefix is not None else parent.prefix
        if prefix is not None:
            body["path_prefix"] = prefix
        if self.label is not None:
            body["label"] = self.label
        return body
