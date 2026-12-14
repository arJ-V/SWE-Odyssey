"""Errors the SDK raises.

Every API answers an error as `{"error": "<code>", "message": "<text>"}`. The SDK raises `ApiError` with
the status, the code and the message; programs branch on `code` (and `status`), never on the message,
which is for people. Codes are listed with each API (docs/api.md, docs/portal-api.md and the runbooks of
the features that add portal routes).
"""

from __future__ import annotations


class MediaVaultError(Exception):
    """Anything the SDK raises on purpose."""


class ApiError(MediaVaultError):
    def __init__(self, status: int, code: str, message: str = "", *, method: str = "", path: str = "",
                 request_id: str | None = None):
        self.status, self.code, self.message = status, code, message or code
        self.method, self.path, self.request_id = method, path, request_id
        where = f"{method} {path} " if method else ""
        tail = f" (request {request_id})" if request_id else ""
        super().__init__(f"{where}-> {status} {code}: {self.message}{tail}")

    @property
    def not_found(self) -> bool:
        return self.status == 404

    @property
    def retryable(self) -> bool:
        return self.status in (429, 502, 503, 504)


class TransferError(MediaVaultError):
    """Bytes could not be sent to or fetched from a presigned link."""

    def __init__(self, what: str, status: int | None, detail: str = ""):
        self.what, self.status = what, status
        super().__init__(f"{what}: {status if status is not None else 'no answer'} {detail}".strip())


class Timeout(MediaVaultError):
    """An asset did not finish within the time the caller allowed."""

    def __init__(self, asset_id: str, state: str | None, seconds: float):
        self.asset_id, self.state, self.seconds = asset_id, state, seconds
        super().__init__(f"{asset_id} still {state} after {seconds:g} s")
