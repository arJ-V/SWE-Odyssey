"""Eval domains: each domain is evaluated on its latest frozen eval set (ADR 0004, ADR 0011)."""

from __future__ import annotations

DOMAINS = ("wiki", "tickets", "faq", "chat")


def known(domain: str) -> bool:
    return domain in DOMAINS
