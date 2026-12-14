"""What the webhooks and portal plugins share (not a plugin). Reads use ll-webhooks' own modules;
changes invoke ll-webhooks, which checks the team; `portal` calls MerchantAPI as the merchant.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SERVICE_DIR = REPO / "services" / "webhooks"
CLIENT_DIR = REPO / "clients" / "python"
FUNCTION = "ll-webhooks"


def use() -> None:
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    for directory in (SERVICE_DIR, CLIENT_DIR):
        if str(directory) not in sys.path:
            sys.path.append(str(directory))


def invoke(payload: dict) -> tuple[bool, dict]:
    """(ok, answer) of a direct invocation of ll-webhooks."""
    from common import aws
    answer = aws.client("lambda").invoke(FunctionName=FUNCTION, Payload=json.dumps(payload).encode())
    body = json.loads(answer["Payload"].read() or b"{}")
    return not answer.get("FunctionError") and "error" not in body, body


def refused(answer: dict) -> int:
    print(f"{FUNCTION}: {answer.get('error', 'failed')}: {answer.get('detail') or answer.get('errorMessage', '')}",
          file=sys.stderr)
    return 1


def merchant_api(merchant_id: str, path: str, query: dict | None = None) -> tuple[int, dict]:
    """GET on MerchantAPI's prod stage as the merchant (X-Merchant-Id)."""
    import urllib.parse
    from common import api_client, settings
    pairs = [(key, str(value)) for key, value in (query or {}).items() if value not in (None, "")]
    if pairs:
        path = f"{path}?{urllib.parse.urlencode(pairs)}"
    return api_client.call("GET", path, api=settings.MERCHANT_API_NAME, headers={"X-Merchant-Id": merchant_id})


def topics_arg(text: str | None) -> list[str] | None:
    if text is None:
        return None
    return [name.strip() for name in text.split(",") if name.strip()]
