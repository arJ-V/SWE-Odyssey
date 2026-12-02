"""The seeded fleet: 60 devices, five of each of the twelve models, across six sites. The first
twelve (one of each model) are installed and active; the others are standby units."""

from __future__ import annotations

MODELS = ("gw-10", "gw-20", "gw-30", "mt-5", "mt-7", "mt-9", "sn-1", "sn-2", "sn-3", "tk-100", "tk-200", "tk-300")
DEVICE_COUNT = 60
ACTIVE_COUNT = 12


def devices() -> list[dict]:
    fleet = []
    for number in range(1, DEVICE_COUNT + 1):
        fleet.append({"device_id": f"dev-{number:04d}", "model": MODELS[(number - 1) % len(MODELS)],
                      "site": f"site-{(number - 1) // 10 + 1:02d}",
                      "status": "active" if number <= ACTIVE_COUNT else "standby"})
    return fleet
