"""Reading a token without its key (ADR 0002, "Credentials and principals").

A root token is ``gk1.<claims>.<sig>``: the claims are base64url (no padding) of a JSON object
with ``jti``, ``ten``, ``sub``, ``scp`` and ``exp``, and optionally ``pfx`` (a path prefix the
token is limited to) and ``par`` (the parent of a child minted by the child endpoint). The
signature is HMAC-SHA256 under the tenant's key, which only the gateway holds: :func:`inspect`
reads what a token claims, and cannot tell whether the gateway will accept it. Use it to look at
a credential, never to decide whether to trust one.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from . import _b64
from .errors import TokenInvalid

PREFIX = "gk1"
"""The format of root-format tokens."""

API_KEY_PREFIX = "gkk_"


@dataclass(frozen=True)
class TokenInfo:
    """What a token claims. ``kind`` is ``root``, or ``child`` for a token the child endpoint
    minted (it names its ``parent``)."""

    kind: str
    tenant: str
    jti: str
    sub: str
    scopes: Tuple[str, ...]
    exp: int
    prefix: Optional[str] = None
    parent: Optional[str] = None
    signature: bytes = field(default=b"", repr=False, compare=False)

    def expired(self, now: Optional[float] = None) -> bool:
        """Whether ``exp`` has passed at ``now`` (Unix seconds; default: this machine's clock).
        The gateway decides expiry by its own clock, which may differ."""
        return self.exp <= (time.time() if now is None else now)

    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes

    def as_dict(self) -> Dict[str, Any]:
        """The inspection as plain data (what the vectors show)."""
        return {
            "kind": self.kind,
            "tenant": self.tenant,
            "jti": self.jti,
            "sub": self.sub,
            "scopes": list(self.scopes),
            "exp": self.exp,
            "prefix": self.prefix,
            "parent": self.parent,
        }


def _string(claims: Dict[str, Any], key: str, required: bool = True) -> Optional[str]:
    value = claims.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise TokenInvalid(f"claim {key} is {'missing' if value is None else 'not a string'}")
    return value


def inspect(token: str) -> TokenInfo:
    """Read a token's claims. Raises :class:`TokenInvalid` for anything that is not a well-formed
    root-format token; a well-formed token with a wrong signature inspects fine."""
    if not isinstance(token, str):
        raise TokenInvalid("a token is a string")
    token = token.strip()
    if token.startswith(API_KEY_PREFIX):
        raise TokenInvalid("this is an API key, not a token; API keys carry no claims")
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != PREFIX:
        raise TokenInvalid(f"not a {PREFIX}.<claims>.<signature> token")
    try:
        raw = _b64.decode(parts[1])
        signature = _b64.decode(parts[2])
    except ValueError as e:
        raise TokenInvalid(f"not a token: {e}") from None
    try:
        claims = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise TokenInvalid("the claims are not JSON") from None
    if not isinstance(claims, dict):
        raise TokenInvalid("the claims are not a JSON object")
    scopes = claims.get("scp")
    if not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes):
        raise TokenInvalid("claim scp is not a list of scopes")
    exp = claims.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, int):
        raise TokenInvalid("claim exp is not Unix seconds")
    parent = _string(claims, "par", required=False)
    return TokenInfo(
        kind="child" if parent is not None else "root",
        tenant=_string(claims, "ten") or "",
        jti=_string(claims, "jti") or "",
        sub=_string(claims, "sub") or "",
        scopes=tuple(scopes),
        exp=exp,
        prefix=_string(claims, "pfx", required=False),
        parent=parent,
        signature=signature,
    )


def is_token(value: str) -> bool:
    """Whether ``value`` inspects as a token (not whether the gateway accepts it)."""
    try:
        inspect(value)
    except TokenInvalid:
        return False
    return True
