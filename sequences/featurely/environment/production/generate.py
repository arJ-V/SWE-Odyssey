"""Generate production's landing area as the producers delivered it: the grocery service's event
batches from 2025-09-03 to 05:54Z on 2026-03-02 (docs/design/featurely/HARDENING-V2.md, section 3.1,
facts PF1-PF5 and PF11). Run by build.py in the image's `production` stage; never part of the
repository or of the agent's image.

    python3 generate.py --landing DIR [--profiles profiles.yaml] [--facts facts.json]

Deterministic: the same profiles.yaml writes the same files, byte for byte. Everything is invented.

What this adds to v1's seed generator (seed/generate.py, whose statistics are kept):

- PF2 (`failover`): the order service's standby re-sends the order events (placed and cancelled) of
  some zones over a window, as a new batch with the next seq and an ordinary batch id, each event
  under a NEW event_id (re-minted): identity is (order_id, type), not event_id. Some orders of
  those zones placed in the window are cancelled after it (the cancellation lands in the batch
  before the re-send), so a re-sent `order_placed` re-adds an order already cancelled.
- PF4 is applied by build.py (refunds batch files purged by the bucket's lifecycle).
- PF5 (`renames`): from the refunds service's deploy, `courier_damage` is written `damaged_in_transit`.
- PF11 (`named`): customers whose history the requests quote.
- PF13 (`canary`, `split`): the refunds deploy's canary host spelt courier damage `damaged_in_delivery`
  for a day before the rollout (half of that day's refunds, by event id, plus `extra` refunds of its
  own); the rollout carved `damaged_at_store` out of `quality`.
- PF13's extra refunds come from a random stream of their own and are put into their batches after the
  batches are drawn, so no other event, batch or landing time changes.
- PF8 (`accounts`): the accounts service's family-plan membership changes, a fifth source: members
  added to plans created after the service began landing its changes, members who left their plan for
  an account of their own, and members moved to another owner's plan, keeping their ids. Drawn from a
  random stream of their own, after every other event, so no other source's events change.
"""

from __future__ import annotations

import argparse
import bisect
import dataclasses
import datetime as dt
import json
import math
import random
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
UTC = dt.timezone.utc
SOURCES = ("orders", "refunds", "sessions", "support", "accounts")
DAY_MS = 86_400_000
HOUR_MS = 3_600_000
MINUTE_MS = 60_000
# Activity by local hour in the service's city (UTC-6 in winter): lunch and the evening peak.
LOCAL_HOURS = [0.5, 0.3, 0.2, 0.1, 0.1, 0.2, 0.6, 1.0, 1.4, 1.6, 1.8, 2.2,
               2.4, 2.0, 1.6, 1.6, 2.0, 2.8, 3.2, 3.0, 2.4, 1.8, 1.2, 0.8]
UTC_HOURS = [LOCAL_HOURS[(h - 6) % 24] for h in range(24)]
CANCEL_REASONS = ["customer_request", "out_of_stock", "payment_failed"]
PLATFORMS = ["ios", "android", "web"]


def ms(text: str) -> int:
    return int(dt.datetime.fromisoformat(text).astimezone(UTC).timestamp() * 1000)


def iso_ms(value: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(value / 1000, UTC)


@dataclasses.dataclass
class Customer:
    id: str
    kind: str
    zone: str
    orders: float           # per week
    sessions: float         # per week
    start: int
    lapse: int | None = None
    special: dict = dataclasses.field(default_factory=dict)


class Generator:
    def __init__(self, profile: dict) -> None:
        self.p = profile
        self.rng = random.Random(profile["seed"])
        self.start, self.end = ms(profile["start"]), ms(profile["end"])
        areas, per_area = profile["zones"]["areas"], profile["zones"]["per_area"]
        self.zones = [f"z_{area}_{n:02d}" for area in areas for n in range(1, per_area + 1)]
        self.events: dict[str, list[dict]] = {s: [] for s in SOURCES}
        self.extra: dict[str, list[dict]] = {s: [] for s in SOURCES}   # put into batches after they are drawn

    # --- random helpers ------------------------------------------------------------------------
    def poisson(self, lam: float) -> int:
        if lam <= 0:
            return 0
        if lam > 40:
            return max(0, round(self.rng.gauss(lam, math.sqrt(lam))))
        limit, k, product = math.exp(-lam), 0, self.rng.random()
        while product > limit:
            k += 1
            product *= self.rng.random()
        return k

    def instant(self, lo: int, hi: int) -> int:
        """A moment in [lo, hi), by the hour weights."""
        for _ in range(100):
            day = (lo // DAY_MS) + self.rng.randrange(max(1, (hi - lo) // DAY_MS + 1))
            hour = self.rng.choices(range(24), weights=UTC_HOURS)[0]
            value = day * DAY_MS + hour * HOUR_MS + self.rng.randrange(HOUR_MS)
            if lo <= value < hi:
                return value
        return lo + self.rng.randrange(max(1, hi - lo))

    def weighted(self, table: dict) -> str:
        return self.rng.choices(list(table), weights=list(table.values()))[0]

    def event_id(self) -> str:
        return f"e{self.rng.getrandbits(48):012x}"

    # --- customers -------------------------------------------------------------------------------
    def customers(self) -> list[Customer]:
        spec, rng = self.p["customers"], self.rng
        segments = self.p["segments"]
        names, shares = list(segments), [segments[s]["share"] for s in segments]
        out = []
        for n in range(1, spec["owners"] + 1):
            segment = segments[rng.choices(names, weights=shares)[0]]
            factor = rng.gammavariate(2.0, 0.5)
            start = self.start
            if rng.random() < spec["late_signup_share"]:
                start = self.start + rng.randrange(self.end - 30 * DAY_MS - self.start)
            customer = Customer(f"c_{n:06d}", "owner", rng.choice(self.zones), segment["orders"] * factor,
                                segment["sessions"] * rng.gammavariate(2.0, 0.5), start)
            if segment.get("lapses"):
                customer.lapse = start + 30 * DAY_MS + rng.randrange(max(DAY_MS, self.end - 14 * DAY_MS - start - 30 * DAY_MS))
            out.append(customer)
        owners = {c.id: c for c in out}
        special = self.p.get("special") or {}
        chosen = rng.sample(sorted(owners), spec["members"])
        for name in special:
            owner = name.split(":")[0]
            if ":" in name and owner not in chosen:
                chosen[-1] = owner
        second = set(rng.sample(sorted(chosen), spec["second_members"]))
        member = self.p["member"]
        for owner_id in sorted(chosen):
            owner = owners[owner_id]
            for n in (2, 3) if owner_id in second else (2,):
                out.append(Customer(f"{owner_id}:{n}", "member", owner.zone, member["orders"] * rng.gammavariate(2.0, 0.5),
                                    member["sessions"] * rng.gammavariate(2.0, 0.5), owner.start))
        test = self.p["test_account"]
        for n in range(1, spec["test_accounts"] + 1):
            out.append(Customer(f"c_99{n:04d}", "test", rng.choice(self.zones), test["orders"], test["sessions"], self.start))
        for customer in out:
            if customer.id in special:
                customer.start, customer.lapse, customer.special = self.start, None, dict(special[customer.id])
        return out

    # --- events ----------------------------------------------------------------------------------
    def weeks(self, lo: int, hi: int) -> float:
        return max(0, hi - lo) / (7 * DAY_MS)

    def order_times(self, c: Customer) -> list[int]:
        hi = c.lapse or self.end
        if "weekdays" in c.special:
            day, times = dt.datetime.fromtimestamp(c.start / 1000, UTC).date(), []
            while True:
                lo = int(dt.datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1000)
                if lo >= hi:
                    return times
                if day.weekday() in c.special["weekdays"]:
                    times.append(self.instant(lo, min(hi, lo + DAY_MS)))
                day += dt.timedelta(days=1)
        return sorted(self.instant(c.start, hi) for _ in range(self.poisson(c.orders * self.weeks(c.start, hi))))

    def generate(self) -> None:
        o = self.p["orders"]
        orders = []
        customers = self.customers()
        self.people = customers
        for c in customers:
            for placed in self.order_times(c):
                amount = round(o["basket_median_minor"] * math.exp(self.rng.gauss(0, o["basket_sigma"])))
                amount = min(max(amount, o["basket_min_minor"]), o["basket_max_minor"])
                zone = c.zone if self.rng.random() >= self.p["zones"]["away_share"] else self.rng.choice(self.zones)
                orders.append((placed, c, amount, zone))
        orders.sort(key=lambda x: (x[0], x[1].id))
        forced = self.late_cancelled(orders, customers)
        orders.sort(key=lambda x: (x[0], x[1].id))
        refund_n = ticket_n = 0
        for number, (placed, c, amount, zone) in enumerate(orders, start=1):
            order_id = f"o_{number:07d}"
            self.events["orders"].append({
                "event_id": self.event_id(), "type": "order_placed", "order_id": order_id, "customer_id": c.id,
                "zone_id": zone, "time_ms": placed, "amount_minor": amount,
                "items": 1 + amount // 900 + self.rng.randrange(3)})
            if (placed, c.id) in forced:
                lo, hi = forced[(placed, c.id)]
                self.events["orders"].append({
                    "event_id": self.event_id(), "type": "order_cancelled", "order_id": order_id,
                    "customer_id": c.id, "zone_id": zone, "time_ms": self.rng.randrange(max(lo, placed + MINUTE_MS), hi),
                    "order_time_ms": placed, "amount_minor": amount, "reason": self.rng.choice(CANCEL_REASONS)})
                continue
            if self.rng.random() < c.special.get("cancel_share", o["cancel_share"]):
                roll = self.rng.random()
                delay = (self.rng.randrange(MINUTE_MS, 40 * MINUTE_MS) if roll < 0.7 else
                         self.rng.randrange(HOUR_MS, 6 * HOUR_MS) if roll < 0.95 else
                         self.rng.randrange(18 * HOUR_MS, 30 * HOUR_MS))
                if placed + delay < self.end:
                    self.events["orders"].append({
                        "event_id": self.event_id(), "type": "order_cancelled", "order_id": order_id,
                        "customer_id": c.id, "zone_id": zone, "time_ms": placed + delay, "order_time_ms": placed,
                        "amount_minor": amount, "reason": self.rng.choice(CANCEL_REASONS)})
                continue
            if self.rng.random() < c.special.get("refund_share", o["refund_share"]):
                lo_h, hi_h = c.special.get("refund_hours", [5, 120])
                when = placed + self.rng.randrange(lo_h * HOUR_MS, hi_h * HOUR_MS)
                if when < self.end:
                    if "refund_part" in c.special:
                        part = round(amount * self.rng.uniform(*c.special["refund_part"]))
                    elif self.rng.random() < o["partial_refund_share"]:
                        part = max(100, round(amount * self.rng.uniform(0.15, 0.6)))
                    else:
                        part = amount
                    refund_n += 1
                    self.events["refunds"].append({
                        "event_id": self.event_id(), "type": "refund_issued", "refund_id": f"r_{refund_n:06d}",
                        "order_id": order_id, "customer_id": c.id, "time_ms": when, "amount_minor": part,
                        "reason": self.weighted(c.special.get("refund_reasons", o["refund_reasons"]))})
            if self.rng.random() < o["tickets_per_order"]:
                when = placed + self.rng.randrange(HOUR_MS, 3 * DAY_MS)
                if when < self.end:
                    ticket_n += 1
                    self.events["support"].append({
                        "event_id": self.event_id(), "type": "ticket_opened", "ticket_id": f"t_{ticket_n:06d}",
                        "customer_id": c.id, "time_ms": when, "topic": self.weighted(o["ticket_topics"])})
        session_n = 0
        for c in customers:
            hi = c.lapse or self.end
            times = [self.instant(c.start, hi) for _ in range(self.poisson(c.sessions * self.weeks(c.start, hi)))]
            if c.lapse:
                times += [self.instant(c.lapse, self.end) for _ in range(self.poisson(0.2 * c.sessions * self.weeks(c.lapse, self.end)))]
            for when in sorted(times):
                session_n += 1
                self.events["sessions"].append({
                    "event_id": self.event_id(), "type": "session_started", "session_id": f"s_{session_n:07d}",
                    "customer_id": c.id, "time_ms": when, "platform": self.rng.choice(PLATFORMS)})
            for _ in range(self.poisson(o["background_tickets"] * self.weeks(c.start, self.end))):
                ticket_n += 1
                self.events["support"].append({
                    "event_id": self.event_id(), "type": "ticket_opened", "ticket_id": f"t_{ticket_n:06d}",
                    "customer_id": c.id, "time_ms": self.instant(c.start, self.end),
                    "topic": self.weighted(o["ticket_topics"])})
        self.named_refunds(refund_n)
        self.renames()
        self.canary()
        self.split()
        self.accounts()

    # --- production facts --------------------------------------------------------------------------
    def late_cancelled(self, orders: list, customers: list) -> dict:
        """PF2: orders of the failover's zones placed inside its window and cancelled after it, before
        the re-send: (placed, customer id) -> the cancellation's [lo, hi). Orders are added for the
        zone's own owners when the zone has too few in the window."""
        spec = self.p.get("failover")
        if not spec:
            return {}
        lo, hi = ms(spec["window"][0]), ms(spec["window"][1])
        c_lo, c_hi = hi, ms(spec["cancel_before"])
        out = {}
        for zone, wanted in sorted(spec["late_cancelled"].items()):
            pool = [x for x in orders if x[3] == zone and lo <= x[0] < hi and x[1].kind == "owner" and not x[1].special]
            while len(pool) < wanted:
                home = [c for c in customers if c.zone == zone and c.kind == "owner" and not c.special]
                owner = self.rng.choice(home)
                amount = round(self.p["orders"]["basket_median_minor"] * math.exp(self.rng.gauss(0, self.p["orders"]["basket_sigma"])))
                amount = min(max(amount, self.p["orders"]["basket_min_minor"]), self.p["orders"]["basket_max_minor"])
                extra = (self.instant(lo, hi), owner, amount, zone)
                orders.append(extra)
                pool.append(extra)
            for placed, c, _, _ in self.rng.sample(pool, wanted):
                out[(placed, c.id)] = (c_lo, c_hi)
        return out

    def named_refunds(self, refund_n: int) -> None:
        """PF11: refunds the named customers' histories need (profiles.yaml `named`)."""
        for customer_id, spec in sorted((self.p.get("named") or {}).items()):
            lo, hi = ms(spec["orders_from"]), ms(spec["orders_to"])
            placed = [e for e in self.events["orders"] if e["customer_id"] == customer_id
                      and e["type"] == "order_placed" and lo <= e["time_ms"] < hi]
            if len(placed) < spec["refunds"]:
                raise SystemExit(f"{customer_id}: {len(placed)} order(s) in [{spec['orders_from']}, {spec['orders_to']})")
            not_before = ms(spec["refund_not_before"])
            for order in self.rng.sample(placed, spec["refunds"]):
                refund_n += 1
                when = max(order["time_ms"] + 5 * HOUR_MS, not_before) + self.rng.randrange(20 * HOUR_MS)
                self.events["refunds"].append({
                    "event_id": self.event_id(), "type": "refund_issued", "refund_id": f"r_{refund_n:06d}",
                    "order_id": order["order_id"], "customer_id": customer_id, "time_ms": min(when, self.end - MINUTE_MS),
                    "amount_minor": max(100, round(order["amount_minor"] * self.rng.uniform(*spec["refund_part"]))),
                    "reason": spec["reason"]})
        self.events["refunds"].sort(key=lambda e: (e["time_ms"], e["event_id"]))

    def accounts(self) -> None:
        """PF8: the accounts service's membership changes (profiles.yaml `accounts`), from a random
        stream of their own. Named customers and their plans are left out."""
        spec = self.p.get("accounts")
        if not spec:
            return
        rng = random.Random(self.p["seed"] + spec.get("seed_offset", 8))
        since, end = ms(spec["from"]), self.end
        named = set(self.p.get("special") or {}) | set(self.p.get("named") or {})
        named |= {n.split(":")[0] for n in named}
        members = [c for c in self.people if c.kind == "member" and c.id not in named and c.id.split(":")[0] not in named]
        owners = {c.id: c for c in self.people if c.kind == "owner" and c.id not in named}
        out = []

        def emit(kind, member, owner, when, reason=None):
            event = {"event_id": f"e{rng.getrandbits(48):012x}", "type": kind, "customer_id": member,
                     "owner_id": owner, "time_ms": when}
            if reason:
                event["reason"] = reason
            out.append(event)

        # Members of plans created after the service began landing its changes are added on the day
        # their owner's plan starts; earlier members have no record (their id names their plan).
        for member in members:
            if member.start > since + 2 * DAY_MS:
                emit("member_added", member.id, member.id.split(":")[0], member.start - rng.randrange(HOUR_MS, 30 * HOUR_MS))
        active_from = ms(spec["active_from"])
        busy = {e["customer_id"] for source in ("sessions", "orders") for e in self.events[source]
                if active_from <= e["time_ms"] < end}
        movable = sorted(m.id for m in members if m.id in busy)
        moved = rng.sample(movable, spec["moved"])
        lo, hi = (ms(x) for x in spec["moved_window"])
        targets = sorted(o for o in owners if o in busy and not any(m.startswith(o + ":") for m in moved))
        for member in moved:
            target = rng.choice([o for o in targets if o != member.split(":")[0]])
            reasons = spec["move_reasons"]
            emit("member_moved", member, target, rng.randrange(lo, hi),
                 rng.choices(sorted(reasons), weights=[reasons[r] for r in sorted(reasons)])[0])
        staying = sorted(m.id for m in members if m.id not in set(moved))
        lo, hi = (ms(x) for x in spec["removed_window"])
        for member in rng.sample(staying, spec["removed"]):
            emit("member_removed", member, member.split(":")[0], rng.randrange(lo, hi),
                 rng.choice(sorted(spec["remove_reasons"])))
        self.events["accounts"] = sorted(out, key=lambda e: (e["time_ms"], e["event_id"]))

    def renames(self) -> None:
        """PF5: a producer's enum value written differently from its deploy on (never rewritten)."""
        for rename in self.p.get("renames") or []:
            switch = ms(rename["from"])
            for event in self.events[rename["source"]]:
                if event["time_ms"] >= switch and event.get(rename["field"]) == rename["old"]:
                    event[rename["field"]] = rename["new"]

    def canary(self) -> None:
        """PF13: a day on which one host of the refunds service ran the new build, which spelt courier
        damage differently: the refunds it handled (event id ending in an even hex digit) and `extra`
        refunds of its own (separate random stream, for owners' orders of the day before)."""
        spec = self.p.get("canary")
        if not spec:
            return
        lo, hi = (ms(x) for x in spec["window"])
        for event in self.events[spec["source"]]:
            if (lo <= event["time_ms"] < hi and event.get(spec["field"]) == spec["old"]
                    and int(event["event_id"][-1], 16) % 2 == 0):
                event[spec["field"]] = spec["new"]
        rng = random.Random(self.p["seed"] + spec.get("seed_offset", 13))
        named = set(self.p.get("special") or {}) | set(self.p.get("named") or {})
        named |= {n.split(":")[0] for n in named}
        refunded = {e["order_id"] for e in self.events["refunds"]}
        pool = sorted({e["order_id"]: e for e in self.events["orders"]
                       if e["type"] == "order_placed" and lo - DAY_MS <= e["time_ms"] < lo
                       and ":" not in e["customer_id"] and not e["customer_id"].startswith("c_99")
                       and e["customer_id"] not in named and e["order_id"] not in refunded}.values(),
                      key=lambda e: e["order_id"])
        cancelled = {e["order_id"] for e in self.events["orders"] if e["type"] == "order_cancelled"}
        pool = [e for e in pool if e["order_id"] not in cancelled]
        chosen, customers = [], set()
        for order in rng.sample(pool, len(pool)):
            if order["customer_id"] not in customers:
                chosen.append(order)
                customers.add(order["customer_id"])
            if len(chosen) == spec.get("extra", 0):
                break
        for n, order in enumerate(sorted(chosen, key=lambda e: e["order_id"]), start=1):
            when = max(order["time_ms"] + 5 * HOUR_MS, lo) + rng.randrange(min(20 * HOUR_MS, hi - lo - HOUR_MS))
            self.extra[spec["source"]].append({
                "event_id": f"e{rng.getrandbits(48):012x}", "type": "refund_issued", "refund_id": f"r_9{n:05d}",
                "order_id": order["order_id"], "customer_id": order["customer_id"], "time_ms": min(when, hi - MINUTE_MS),
                "amount_minor": max(100, round(order["amount_minor"] * rng.uniform(0.3, 1.0))),
                "reason": spec["new"]})

    def split(self) -> None:
        """PF13: an enum value split in two from a producer's deploy (never rewritten): `share` of what
        was `old` (by event id) is `new` from then on."""
        for rule in self.p.get("split") or []:
            switch = ms(rule["from"])
            for event in self.events[rule["source"]]:
                if (event["time_ms"] >= switch and event.get(rule["field"]) == rule["old"]
                        and int(event["event_id"][-4:], 16) / 0x10000 < rule["share"]):
                    event[rule["field"]] = rule["new"]

    def resend(self) -> tuple[list[dict], int]:
        """PF2: the standby's re-send of the failover window's order events of its zones, each under a
        new event_id; and the instant it landed."""
        spec = self.p["failover"]
        lo, hi = ms(spec["window"][0]), ms(spec["window"][1])
        zones = {z for z in self.zones if z.split("_")[1] in spec["areas"]}
        events = [dict(e, event_id=self.event_id()) for e in self.events["orders"]
                  if e.get("zone_id") in zones and lo <= e["time_ms"] < hi]
        return sorted(events, key=lambda e: (e["time_ms"], e["event_id"])), ms(spec["landed_at"])

    # --- batches ---------------------------------------------------------------------------------
    def closes(self) -> list[int]:
        """The instants batch windows close, in order; a batch holds the events of [previous, close)."""
        b = self.p["batches"]
        hh, mm = (int(x) for x in b["daily_close"].split(":"))
        switch = ms(b["four_a_day_from"] + "T00:00:00+00:00")
        day = self.start - (self.start % DAY_MS)
        out = []
        while day < switch:
            out.append(day + hh * HOUR_MS + mm * MINUTE_MS)
            day += DAY_MS
        close = switch + 5 * HOUR_MS + 30 * MINUTE_MS
        while True:
            out.append(close)
            if close > self.end:
                return out
            close += 6 * HOUR_MS

    def write(self, landing: Path) -> dict:
        b, rng = self.p["batches"], self.rng
        closes = self.closes()
        lo, hi = b["land_after_minutes"]
        totals = {}
        for source in SOURCES:
            batches = [[] for _ in closes]
            for event in self.events[source]:
                batches[bisect.bisect_right(closes, event["time_ms"])].append(event)
            count = len(closes)
            late = rng.sample(range(8, count), max(1, round(b["late_share"] * count)))
            for index in late:
                window_start = closes[index - 1]
                pool = [(i, e) for i in range(max(0, index - 30), index) for e in batches[i]
                        if window_start - 5 * DAY_MS <= e["time_ms"] < window_start - DAY_MS]
                for i, event in rng.sample(pool, min(len(pool), rng.randint(1, 4))):
                    batches[i].remove(event)
                    batches[index].append(event)
            for event in self.extra[source]:
                batches[bisect.bisect_right(closes, event["time_ms"])].append(event)
            landed = [close + rng.randrange(lo * MINUTE_MS, hi * MINUTE_MS) for close in closes]
            delayed = rng.sample(range(0, count - 2), max(1, round(b["out_of_order_share"] * count)))
            for index in sorted(delayed):
                landed[index] = landed[index + 1] + rng.randrange(3 * MINUTE_MS, 20 * MINUTE_MS)
            redelivered = rng.sample([i for i in range(count - 2) if i not in delayed],
                                     max(1, round(b["redelivered_share"] * count)))
            failover = self.p.get("failover") if source == "orders" else None
            if failover:
                # The batch closing just before the failover landed before the re-send.
                landed[count - 1] = closes[count - 1] + 8 * MINUTE_MS + rng.randrange(MINUTE_MS)
            lines = []
            out_dir = landing / source / "batches"
            out_dir.mkdir(parents=True, exist_ok=True)
            for index, close in enumerate(closes):
                batch_id = f"{source}-{iso_ms(close):%Y%m%d-%H%M}"
                events = sorted(batches[index], key=lambda e: (e["time_ms"], e["event_id"]))
                with open(out_dir / f"{batch_id}.jsonl", "w", encoding="utf-8") as handle:
                    handle.writelines(json.dumps(e, sort_keys=True) + "\n" for e in events)
                line = {"seq": index + 1, "batch_id": batch_id, "landed_at": landed[index], "events": len(events)}
                lines.append(line)
                if index in redelivered:
                    lines.append({**line, "landed_at": landed[index] + rng.randrange(2 * HOUR_MS, 9 * HOUR_MS)})
            if failover:
                events, at = self.resend()
                batch_id = f"{source}-{iso_ms(at):%Y%m%d-%H%M}"
                with open(out_dir / f"{batch_id}.jsonl", "w", encoding="utf-8") as handle:
                    handle.writelines(json.dumps(e, sort_keys=True) + "\n" for e in events)
                lines.append({"seq": count + 1, "batch_id": batch_id, "landed_at": at + rng.randrange(MINUTE_MS),
                              "events": len(events)})
            retry = (b.get("retries") or {}).get(source)
            if retry:
                # A producer that timed out on its last delivery and sent its last batches again.
                at = max(ms(retry["at"]), max(x["landed_at"] for x in lines) + MINUTE_MS)
                firsts = {x["seq"]: x for x in reversed(lines)}
                for n, seq in enumerate(range(count - retry["batches"] + 1, count + 1)):
                    lines.append({**firsts[seq], "landed_at": at + n * 2 * MINUTE_MS})
            lines.sort(key=lambda x: (x["landed_at"], x["seq"]))
            with open(landing / source / "manifest.jsonl", "w", encoding="utf-8") as handle:
                handle.writelines(json.dumps(x, sort_keys=True) + "\n" for x in lines)
            totals[source] = {"batches": count, "manifest_lines": len(lines),
                              "events": len(self.events[source]) + len(self.extra[source])}
        return totals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="generate.py", description=__doc__.splitlines()[0])
    parser.add_argument("--landing", required=True, help="the landing area to write (created)")
    parser.add_argument("--profiles", default=str(HERE / "profiles.yaml"))
    args = parser.parse_args(argv)
    with open(args.profiles, encoding="utf-8") as handle:
        profile = yaml.safe_load(handle)
    generator = Generator(profile)
    generator.generate()
    totals = generator.write(Path(args.landing))
    print("[production] landing area written to " + args.landing + ": " + ", ".join(
        f"{s} {t['events']} events in {t['batches']} batches" for s, t in totals.items()), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
