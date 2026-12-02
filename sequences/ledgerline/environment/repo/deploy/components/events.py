"""Events: the ledger-bus event bus."""

from support import ensure_bus, log

ORDER = 30

BUS = "ledger-bus"


def deploy() -> None:
    ensure_bus(BUS)
    log(f"events ready: {BUS}")
