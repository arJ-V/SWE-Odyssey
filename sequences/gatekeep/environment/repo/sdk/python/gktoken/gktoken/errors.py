"""Errors. Every error has the `code` the gateway would use for the same thing where there is one
(`token_invalid`), or one of the SDK's own (`caveat_invalid`, `gateway_unreachable`,
`bad_response`). A refusal by the gateway carries the gateway's code, status, message and
correlation id, which is what gatekeep support asks for."""
from __future__ import annotations

from typing import Optional


class GkTokenError(Exception):
    """Base class. `code` is stable; the message is for people."""

    code = "gktoken_error"

    def __init__(self, message: str, code: Optional[str] = None):
        super().__init__(message)
        if code is not None:
            self.code = code


class TokenInvalid(GkTokenError):
    """The string is not a gatekeep token (the gateway would answer 401 `token_invalid`)."""

    code = "token_invalid"


class CaveatInvalid(GkTokenError):
    """The caveat is malformed: refused before anything is sent."""

    code = "caveat_invalid"


class GatewayError(GkTokenError):
    """The gateway refused the request, could not be reached, or answered something unexpected.

    `status` is the HTTP status (None when there was no answer); `correlation_id` is the gateway's
    id for the request, to quote to gatekeep support."""

    def __init__(self, code: str, message: str, status: Optional[int] = None, correlation_id: Optional[str] = None):
        super().__init__(message, code)
        self.status = status
        self.correlation_id = correlation_id

    def __str__(self) -> str:
        text = f"{self.code}: {self.args[0]}"
        if self.status is not None:
            text += f" (HTTP {self.status}" + (f", correlation id {self.correlation_id}" if self.correlation_id else "") + ")"
        return text
