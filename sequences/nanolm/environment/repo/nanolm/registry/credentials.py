"""Where the registry and store credentials come from.

The platform writes an identity as ``credentials.env`` (``KEY=VALUE`` lines). In the workstation
shell ``NANOLM_CREDENTIALS`` names it (``/shared/agent/credentials.env``); a job or tool started
with the variables already in its environment uses those. Variables in the environment win over
the file, so a caller can point one command at another identity.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_FILE = "/shared/agent/credentials.env"
STORE_ENDPOINT = "http://lmstore:9000"
BUCKET = "nanolm"


def _file_values() -> dict[str, str]:
    path = Path(os.environ.get("NANOLM_CREDENTIALS", DEFAULT_FILE))
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def get(name: str, default: str | None = None) -> str | None:
    if name in os.environ:
        return os.environ[name]
    return _file_values().get(name, default)


def pg_params() -> dict[str, str]:
    params = {}
    for env, key in (("PGHOST", "host"), ("PGPORT", "port"), ("PGDATABASE", "dbname"), ("PGUSER", "user"),
                     ("PGPASSWORD", "password"), ("PGSSLMODE", "sslmode")):
        value = get(env)
        if value:
            params[key] = value
    params.setdefault("dbname", "nanolm")
    params.setdefault("connect_timeout", "10")
    return params


def store_params() -> dict[str, str]:
    return {
        "endpoint": get("AWS_ENDPOINT_URL_S3") or get("NANOLM_STORE_ENDPOINT") or STORE_ENDPOINT,
        "access_key": get("AWS_ACCESS_KEY_ID") or "",
        "secret_key": get("AWS_SECRET_ACCESS_KEY") or "",
        "bucket": get("NANOLM_BUCKET") or BUCKET,
    }
