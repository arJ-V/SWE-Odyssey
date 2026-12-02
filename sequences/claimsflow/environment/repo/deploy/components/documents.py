"""Claim documents: bucket cf-documents."""

import support

ORDER = 20


def deploy() -> None:
    support.ensure_bucket("cf-documents")
    support.log("documents bucket ready")
