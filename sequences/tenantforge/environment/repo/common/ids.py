"""Identifiers: tenant ids are 12 lowercase base32 characters; job ids are caller-chosen or random."""

from __future__ import annotations

import base64
import os
import re
import uuid

TENANT_ID = re.compile(r"^[a-z2-7]{12}$")
JOB_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def new_tenant_id() -> str:
    return base64.b32encode(os.urandom(8)).decode().lower()[:12]


def is_tenant_id(value) -> bool:
    return isinstance(value, str) and bool(TENANT_ID.match(value))


def new_job_id() -> str:
    return uuid.uuid4().hex
