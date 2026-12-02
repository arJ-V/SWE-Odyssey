"""The reference data set: 300 parcels on the five routes of config/routes.yaml, with their journeys.

Generated, not stored: the same parcels and events every time (a fixed linear congruential
generator, no library randomness), so the data set is identical in every environment.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

NAME = "reference-2025-03"
PARCELS = 300
ROUTES = ["RT-101", "RT-102", "RT-103", "RT-104", "RT-105"]
HUBS = ["HAM-H1", "HAM-H2", "BRE-H1", "HAN-X4", "LUN-H1", "KIE-H2", "OLD-S7", "CUX-S2"]
DEPOTS = {"RT-101": "HAM-D1", "RT-102": "HAM-D1", "RT-103": "BRE-D2", "RT-104": "BRE-D2", "RT-105": "LUN-D3"}
FIRST = ["Mara", "Jonas", "Ilse", "Tariq", "Greta", "Emil", "Sanne", "Pavel", "Lotte", "Arvid", "Nele", "Okan"]
LAST = ["Brandt", "Okafor", "Lindqvist", "Marek", "Thiessen", "Vogel", "Ansari", "Petersen", "Yilmaz", "Dorn"]
STREETS = ["Kaistrasse", "Am Deich", "Lindenweg", "Schleusenufer", "Marktgasse", "Heidering", "Zollhof", "Moorkamp"]
START = datetime(2025, 3, 3, 6, 0, 0, tzinfo=timezone.utc)


class Sequence:
    """Deterministic pseudo-random numbers (the same on every Python version)."""

    def __init__(self, seed: int):
        self.state = seed

    def below(self, bound: int) -> int:
        self.state = (self.state * 6364136223846793005 + 1442695040888963407) % (1 << 64)
        return (self.state >> 33) % bound

    def pick(self, options: list):
        return options[self.below(len(options))]


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def journey(number: int) -> list[dict]:
    """The events (v1 envelopes) of reference parcel `number` (1-based), in event-time order."""
    rng = Sequence(20250303 + number * 7919)
    parcel_id = f"PG-{number:06d}"
    route_id = ROUTES[(number - 1) % len(ROUTES)]
    moment = START + timedelta(minutes=7 * number + rng.below(5))
    seq = 0
    events: list[dict] = []

    def add(kind: str, source: str, payload: dict, gap: tuple[int, int]) -> None:
        nonlocal moment, seq
        moment += timedelta(minutes=gap[0] + rng.below(gap[1] - gap[0]), seconds=rng.below(60))
        seq += 1
        events.append({"v": 1, "type": kind, "parcel_id": parcel_id, "occurred_at": iso(moment), "source": source,
                       "payload": {"seq": seq, **payload}})

    recipient = f"{rng.pick(FIRST)} {rng.pick(LAST)}, {rng.pick(STREETS)} {1 + rng.below(140)}"
    add("registered", "booking", {"route_id": route_id, "recipient": recipient,
                                  "service": "express" if rng.below(5) == 0 else "standard",
                                  "weight_g": 150 + rng.below(18000)}, (0, 30))
    outcome = rng.below(100)
    for _ in range(2 + rng.below(2 if outcome < 70 else 3)):
        hub = rng.pick(HUBS)
        add("in_transit", f"hub-{hub.lower()}", {"facility": hub, "note": f"sorted to chute {1 + rng.below(48)}"}, (90, 600))
    if outcome < 70:
        depot = DEPOTS[route_id]
        van = f"van-{route_id[-3:]}-{1 + rng.below(6)}"
        add("in_transit", f"depot-{depot.lower()}", {"facility": depot, "note": "arrived at delivery depot"}, (120, 480))
        add("out_for_delivery", van, {"vehicle": van.upper(), "stop": 1 + rng.below(60)}, (240, 900))
        if outcome < 34 and rng.below(5) == 0:
            add("in_transit", f"depot-{depot.lower()}", {"facility": depot, "note": "not home, back at depot"}, (300, 600))
            add("out_for_delivery", van, {"vehicle": van.upper(), "stop": 1 + rng.below(60)}, (600, 1200))
        if outcome < 34:
            add("delivered", f"handheld-{1 + rng.below(40)}", {"signed_by": recipient.split(",")[0]}, (20, 420))
    elif outcome < 80:
        add("returned", "returns-desk", {"reason": rng.pick(["refused", "address unknown", "damaged"])}, (600, 2400))
    return events


def parcels():
    """(parcel_id, route_id, events) for every reference parcel."""
    for number in range(1, PARCELS + 1):
        events = journey(number)
        yield events[0]["parcel_id"], events[0]["payload"]["route_id"], events
