"""Calling the operator console (AdminAPI) from tools and ledgerctl, as a console team."""

from __future__ import annotations

from common import api_client, settings


def call(method: str, path: str, body: dict | None = None, *, operator: str) -> tuple[int, dict]:
    return api_client.call(method, path, body, api=settings.ADMIN_API_NAME, headers={"X-Operator": operator})
