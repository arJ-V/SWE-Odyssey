"""The control plane's tables: releases (release records) and locks (the deploy lock)."""

import support

ORDER = 30


def deploy() -> None:
    support.ensure_table("releases", "service", sort="release_id")
    support.ensure_table("locks", "service", ttl="expires_at")
