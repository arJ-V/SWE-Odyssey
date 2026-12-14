"""Generate the vendors' drops of duckhouse (docs/design/duckhouse/SEQUENCE.md, "The vendors' files").

    python -I -B generate.py <landing root> [<manifest path>] [--full <dir>]

Deterministic (fixed seed). Run in the platform-data image's build with the graders' toolchain
(pyarrow and pytz); the repository never holds these files. Writes:

  tallybird/{customers,subscription_events,invoices,invoice_lines,credit_notes}/dt=D/b-D-01.csv
      (a re-sent day also has b-D-02.csv, delivered three days later)
  rookbook/accounts/dt=D/accounts.jsonl
  siskin/events/dt=D/part-{0,1}.parquet, siskin/org_directory/dt=D/directory.csv (from 2026-10-12)
  plover/{tickets,ticket_events}/dt=D/export.csv

The whole history goes to the full root (--full; a temporary directory when not given), which the close
and the production replay read in the image's build. The landing root is what main mounts: the same files,
except that Siskin's events are kept for the landing window only (LANDING_DAYS days up to END), and
Siskin's re-export of one partition (REEXPORT) has replaced that partition's files.

Nothing else goes under the landing root: the drops are mounted in the agent's container, so no file about the
data may sit beside them. The manifest (the counts and planted facts the fact probes and the platform
probe check, and a digest of the drop tree that ties it to these drops) is written only when a manifest
path outside the drop root is given. The image's build gives none; the graders' copy is checked in at
sequences/duckhouse/testing/fact_probes/manifest.json (regenerate it with that directory's
regen_manifest.sh) and never enters an image.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytz

SEED = 20261031
START = dt.date(2026, 6, 1)
END = dt.date(2026, 10, 31)
DAYS = [START + dt.timedelta(days=i) for i in range((END - START).days + 1)]
RESENT_DAYS = [dt.date(2026, 7, 9), dt.date(2026, 9, 17), dt.date(2026, 10, 12)]
CLOSES = {dt.date(2026, 6, 1): dt.date(2026, 7, 3), dt.date(2026, 7, 1): dt.date(2026, 8, 5),
          dt.date(2026, 8, 1): dt.date(2026, 9, 3), dt.date(2026, 9, 1): dt.date(2026, 10, 5)}
MARKER_SWITCH = dt.date(2026, 9, 15)       # the first Rookbook file with segment = 'Internal'
DIRECTORY_START = dt.date(2026, 10, 12)    # Siskin's organizations per workspace
# Hardening (2026-12-05; docs/design/duckhouse/SEQUENCE.md, "Hardening"). Choices below use R2, never R, so
# every draw of the main stream (and with it every other file) is what it was before.
VAT_KIND_FROM = dt.date(2026, 8, 17)       # DH-02: from this delivery day Tallybird writes VAT lines as kind 'vat'
DIRECTORY_PARTIAL = {dt.date(2026, 10, 17): 1, dt.date(2026, 10, 23): 1, dt.date(2026, 10, 31): 2}
#                                          # DH-07: days whose directory lacks one enterprise account's workspaces
RELINK_AT = dt.datetime(2026, 6, 16, 15, 0, tzinfo=dt.timezone.utc)   # DH-08: a billing reference moved
# Version 2 (docs/design/duckhouse/HARDENING-V2.md), also from R2 only.
ADDON_KIND_FROM = dt.date(2026, 9, 7)      # DH-02: seat add-ons bought mid-period billed as their own lines
LANDING_DAYS = 35                          # Siskin keeps 35 days of event files in the landing
REEXPORT = (dt.date(2026, 9, 30), dt.date(2026, 10, 24))   # DH-04: (partition, the day Siskin replaced it,
#                                                            truncated after an export bug)
UTC = pytz.utc
DUBLIN = pytz.timezone("Europe/Dublin")
CHICAGO = pytz.timezone("America/Chicago")
TB_TS_SENTINEL = "1900-01-01 00:00:00"

R = random.Random(SEED)
R2 = random.Random(SEED + 7)

PLANS = {  # plan -> (pricing, {currency: monthly price minor})
    "trial": ("flat", {"EUR": 0, "GBP": 0, "USD": 0}),
    "internal": ("flat", {"EUR": 0, "GBP": 0, "USD": 0}),
    "starter": ("flat", {"EUR": 4500, "GBP": 3900, "USD": 4900}),
    "team": ("per_seat", {"EUR": 1400, "GBP": 1200, "USD": 1500}),
    "business": ("per_seat", {"EUR": 2900, "GBP": 2500, "USD": 3200}),
    "enterprise": ("flat", {"EUR": 410000, "GBP": 360000, "USD": 450000}),
}
PAID = ["starter", "team", "business", "enterprise"]
COUNTRIES = {"IE": "EUR", "DE": "EUR", "FR": "EUR", "NL": "EUR", "ES": "EUR", "GB": "GBP", "US": "USD",
             "CA": "USD", "BR": "USD", "AU": "USD", "SG": "USD", "JP": "USD", "SE": "USD"}
VAT = {"IE": 23, "DE": 19, "FR": 20, "NL": 21, "ES": 21, "GB": 20}
NAME_A = ["Amber", "Basalt", "Cobalt", "Driftwood", "Ember", "Fjord", "Granite", "Harbor", "Indigo", "Juniper",
          "Kestrel", "Lumen", "Meridian", "Nimbus", "Onyx", "Pinecone", "Quarry", "Rowan", "Saffron", "Tundra",
          "Umber", "Vellum", "Willow", "Yarrow", "Zephyr", "Alder", "Bramble", "Cinder", "Dune", "Estuary"]
NAME_B = ["Analytics", "Labs", "Logistics", "Health", "Robotics", "Foods", "Freight", "Media", "Studios",
          "Systems", "Works", "Partners", "Supply", "Energy", "Retail", "Learning", "Finance", "Clinics"]
REPS = ["ada.byrne", "ben.okafor", "carla.mendes", "dev.patel", "elin.strand", "femi.adeyemi", "gus.lindqvist",
        "hana.sato", "ivo.kovac", "jo.murphy"]
AGENTS = ["aoife", "bilal", "chen", "dara", "esme", "farid", "greta", "hugo"]


# --- time --------------------------------------------------------------------------------------------

def utc(y, m, d, hh=0, mm=0, ss=0) -> dt.datetime:
    return dt.datetime(y, m, d, hh, mm, ss, tzinfo=UTC)


def local_wall(instant: dt.datetime, zone) -> str:
    return instant.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S")


def safe_dublin(instant: dt.datetime) -> dt.datetime:
    """No Tallybird wall-clock time in the hour Dublin repeats on 2026-10-25 (01:00-02:00 local)."""
    local = instant.astimezone(DUBLIN)
    if local.date() == dt.date(2026, 10, 25) and local.hour == 1:
        return instant + dt.timedelta(hours=2)
    return instant


def dublin(instant: dt.datetime) -> str:
    return local_wall(safe_dublin(instant), DUBLIN)


def dublin_date(instant: dt.datetime) -> dt.date:
    return safe_dublin(instant).astimezone(DUBLIN).date()


def chicago(instant: dt.datetime) -> str:
    return local_wall(instant, CHICAGO)


def iso_offset(instant: dt.datetime) -> str:
    return instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def iso_z(instant: dt.datetime) -> str:
    return instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def extraction(day: dt.date) -> dt.datetime:
    """Rookbook's export runs at 02:00 Chicago time."""
    return CHICAGO.localize(dt.datetime(day.year, day.month, day.day, 2, 0, 0)).astimezone(UTC)


def export_time(day: dt.date, batch: int = 1) -> dt.datetime:
    """When Tallybird wrote a day's batch: 01:15 Dublin the next morning (a re-send three days later)."""
    base = DUBLIN.localize(dt.datetime(day.year, day.month, day.day, 1, 15)) + dt.timedelta(days=1)
    return (base + dt.timedelta(days=3 if batch == 2 else 0)).astimezone(UTC)


def rand_time(day: dt.date, zone, h0=8, h1=18) -> dt.datetime:
    local = zone.localize(dt.datetime(day.year, day.month, day.day, R.randint(h0, h1 - 1), R.randint(0, 59),
                                      R.randint(0, 59)))
    return local.astimezone(UTC)


def month_of(day: dt.date) -> dt.date:
    return day.replace(day=1)


def add_months(day: dt.date, n: int) -> dt.date:
    y, m = divmod(day.month - 1 + n, 12)
    return dt.date(day.year + y, m + 1, 1)


def close_of(instant_month: dt.date) -> dt.date | None:
    return CLOSES.get(instant_month)


# --- accounts and customers ------------------------------------------------------------------------

class Account:
    def __init__(self, number: int, kind: str) -> None:
        self.number, self.kind = number, kind
        self.id = f"RB-{number:06d}"
        self.name = f"{R.choice(NAME_A)} {R.choice(NAME_B)}"
        self.domain = self.name.lower().replace(" ", "") + R.choice([".example", ".example.com", ".example.net"])
        self.country = R.choice(list(COUNTRIES))
        self.segment = R.choice(["SMB", "SMB", "SMB", "Mid-Market", "Mid-Market", "Enterprise"])
        self.owner = R.choice(REPS) + "@corp.example"
        self.billing_ref = "N/A"
        self.is_test = "N"
        self.created = utc(2026, 6, 1)
        self.edits: list[tuple[dt.datetime, dict]] = []   # (when, field -> value)
        self.deleted: dt.datetime | None = None
        self.restored: dt.datetime | None = None
        self.merged: tuple[dt.datetime, str] | None = None
        self.churned_on = "1900-01-01"

    def edit(self, when: dt.datetime, **fields) -> None:
        self.edits.append((when, fields))


def build_accounts() -> list[Account]:
    numbers = sorted(R.sample(range(1100, 8999), 200))
    R.shuffle(numbers)
    accounts = [Account(n, "customer") for n in numbers[:186]]
    old_internal = [Account(n, "internal_old") for n in numbers[186:194]]
    new_internal = [Account(n, "internal_new") for n in numbers[194:200]]
    for a in accounts:
        if R.random() < 0.8:
            a.created = rand_time(dt.date(2025, 1, 1) + dt.timedelta(days=R.randint(0, 500)), CHICAGO)
        else:
            a.created = rand_time(START + dt.timedelta(days=R.randint(0, 140)), CHICAGO)
    for a in old_internal:
        a.created = rand_time(dt.date(2025, 3, 1) + dt.timedelta(days=R.randint(0, 300)), CHICAGO)
        a.segment, a.is_test, a.country = "N/A", "Y", "IE"
        a.name, a.domain = f"Duckhouse {R.choice(['Sandbox', 'QA', 'Demo', 'Training', 'Sales Demo', 'Staging'])} {a.number % 97}", "duckhouse.example"
        # The CRM's new marker, set on 14 September (from the 2026-09-15 file on).
        a.edit(CHICAGO.localize(dt.datetime(2026, 9, 14, 16, 0) + dt.timedelta(minutes=R.randint(0, 50))).astimezone(UTC),
               segment="Internal", is_test="")
    for a in new_internal:
        a.created = rand_time(dt.date(2026, 9, 16) + dt.timedelta(days=R.randint(0, 38)), CHICAGO)
        a.segment, a.is_test, a.country = "Internal", "", "IE"
        a.name, a.domain = f"Duckhouse {R.choice(['Sandbox', 'QA', 'Demo', 'Partner Demo'])} {a.number % 97}", "duckhouse.example"
    everyone = accounts + old_internal + new_internal
    # Edits sales operations makes over the summer: owners, segments, names (untracked), billing refs.
    for a in R.sample(accounts, 40):
        a.edit(rand_time(START + dt.timedelta(days=R.randint(1, 150)), CHICAGO), owner=R.choice(REPS) + "@corp.example")
    for a in R.sample(accounts, 15):
        a.edit(rand_time(START + dt.timedelta(days=R.randint(1, 150)), CHICAGO),
               segment=R.choice(["SMB", "Mid-Market", "Enterprise"]))
    for a in R.sample(everyone, 30):
        a.edit(rand_time(START + dt.timedelta(days=R.randint(1, 150)), CHICAGO),
               name=a.name + R.choice([" Ltd", " Inc", " GmbH", " BV"]))
    return everyone


# --- Tallybird ------------------------------------------------------------------------------------

class Sub:
    def __init__(self, sid: str, customer: dict, start: dt.datetime, plan: str, seats: int | None) -> None:
        self.id, self.customer, self.start = sid, customer, start
        self.events: list[dict] = []
        self.plan, self.seats = plan, seats


def seats_for(plan: str) -> int | None:
    return R.randint(3, 60) if PLANS[plan][0] == "per_seat" else None


def pick_plan(segment: str) -> str:
    if segment == "Enterprise":
        return R.choice(["enterprise", "business", "business"])
    if segment == "Mid-Market":
        return R.choice(["business", "team", "team"])
    return R.choice(["starter", "starter", "team"])


def main() -> int:
    import tempfile
    args = sys.argv[1:]
    full_arg = None
    if "--full" in args:
        i = args.index("--full")
        full_arg = Path(args[i + 1])
        del args[i:i + 2]
    landing = Path(args[0])
    manifest_path = Path(args[1]).resolve() if len(args) > 1 else None
    if manifest_path is not None and manifest_path.is_relative_to(landing.resolve()):
        raise SystemExit(f"the manifest must not be written under the drop root: {manifest_path}")
    scratch = None
    if full_arg is None:
        scratch = tempfile.TemporaryDirectory(prefix="dh-full-")
        full_arg = Path(scratch.name)
    root = full_arg
    root.mkdir(parents=True, exist_ok=True)
    accounts = build_accounts()
    by_id = {a.id: a for a in accounts}
    customers_acc = [a for a in accounts if a.kind == "customer"]

    # Merges (6, one chain), deletions (4, one restored), churn (12). Merges, deletions and the restore
    # all happen in June, before the first close: the crosswalk maps customers through the latest
    # export, so a mapping that changed after a close would move signed revenue between accounts, which
    # the base's adjustments do not book (SEQUENCE.md, deviations).
    pool = R.sample(customers_acc, 40)
    merge_pairs = [(pool[0], pool[1]), (pool[2], pool[3]), (pool[4], pool[5]), (pool[6], pool[7])]
    chain = (pool[8], pool[9], pool[10])   # C -> D, then D -> E
    deletions, churners = pool[11:15], pool[15:27]
    enterprise = pool[27:30]
    for a in enterprise:
        a.segment, a.created = "Enterprise", rand_time(dt.date(2025, 2, 1) + dt.timedelta(days=R.randint(0, 200)), CHICAGO)
    for i, (loser, winner) in enumerate(merge_pairs):
        loser.created = min(loser.created, utc(2026, 5, 1))
        winner.created = min(winner.created, utc(2026, 5, 1))
        loser.merged = (rand_time(dt.date(2026, 6, 5) + dt.timedelta(days=4 * i + R.randint(0, 2)), CHICAGO), winner.id)
    c, d, e = chain
    for a in chain:
        a.created = min(a.created, utc(2026, 5, 1))
    c.merged = (rand_time(dt.date(2026, 6, 10), CHICAGO), d.id)
    d.merged = (rand_time(dt.date(2026, 6, 24), CHICAGO), e.id)
    for i, a in enumerate(deletions):
        a.created = min(a.created, utc(2026, 5, 1))
        a.deleted = rand_time(dt.date(2026, 6, 4) + dt.timedelta(days=5 * i + R.randint(0, 2)), CHICAGO)
    deletions[0].restored = deletions[0].deleted + dt.timedelta(days=9, hours=3)
    for a in churners:
        a.created = min(a.created, utc(2026, 4, 1))
        when = rand_time(dt.date(2026, 6, 15) + dt.timedelta(days=R.randint(0, 120)), CHICAGO)
        a.edit(when, churned_on=when.astimezone(CHICAGO).date().isoformat())
        a.churn_at = when

    # Tallybird customers: every customer account but a few, the two sales demos, three staff
    # customers on the internal plan, and six customers no account ever names.
    customers: list[dict] = []

    def new_customer(account: Account | None, created: dt.datetime, country: str) -> dict:
        ref = "cus_" + "%08x" % R.getrandbits(32)
        cust = {"ref": ref, "account": account, "created": created, "country": country,
                "currency": COUNTRIES[country], "name": (account.name if account else
                                                         f"{R.choice(NAME_A)} {R.choice(NAME_B)} (self-serve)")}
        customers.append(cust)
        return cust

    billed = [a for a in customers_acc if R.random() < 0.97 or a in merge_pairs[0] or a in chain or a in enterprise]
    for a in billed:
        cust = new_customer(a, a.created + dt.timedelta(minutes=R.randint(30, 600)), a.country)
        if a.created < utc(2026, 6, 1) or R.random() < 0.9:
            a.billing_ref = cust["ref"]
        else:   # sales ops links the billing account a few days later
            a.edit(cust["created"] + dt.timedelta(days=R.randint(1, 2), hours=R.randint(0, 6)), billing_ref=cust["ref"])
    internal_old = [a for a in accounts if a.kind == "internal_old"]
    demos = internal_old[:2]
    for a in demos:
        a.name = f"Duckhouse Sales Demo {a.number % 97}"
        cust = new_customer(a, a.created + dt.timedelta(hours=2), "IE")
        a.billing_ref = cust["ref"]
        cust["demo"] = True
    for a in internal_old[2:5]:
        cust = new_customer(a, a.created + dt.timedelta(hours=1), "IE")
        a.billing_ref = cust["ref"]
        cust["internal_plan"] = True
    # DH-08: sales operations linked one customer to the wrong account and moved it to the right one on
    # 16 June, before the first close (the history shows both; the latest export only the right one).
    special = set(merge_pairs[0] + merge_pairs[1] + merge_pairs[2] + merge_pairs[3]) | set(chain) | set(deletions) \
        | set(churners) | set(enterprise)
    unlinked = sorted((a for a in customers_acc if a.billing_ref == "N/A" and a not in special and a.created < utc(2026, 5, 1)
                       and not any("billing_ref" in f for _, f in a.edits)), key=lambda a: a.number)
    linked = sorted((a for a in customers_acc if a.billing_ref != "N/A" and a not in special and a.created < utc(2026, 5, 1)
                     and not any("billing_ref" in f for _, f in a.edits)), key=lambda a: a.number)
    relink_from, relink_to = unlinked[0], linked[len(linked) // 2]
    relink_ref = relink_to.billing_ref
    relink_from.billing_ref, relink_to.billing_ref = relink_ref, "N/A"
    relink_from.edit(RELINK_AT, billing_ref="N/A")
    relink_to.edit(RELINK_AT + dt.timedelta(hours=3), billing_ref=relink_ref)
    for _ in range(6):
        new_customer(None, rand_time(dt.date(2025, 6, 1) + dt.timedelta(days=R.randint(0, 480)), DUBLIN),
                     R.choice(list(COUNTRIES)))

    # Subscriptions and their events.
    subs: list[Sub] = []
    evt_counter = [100000]

    def add_event(sub: Sub, etype: str, plan: str, seats: int | None, effective: dt.datetime | None,
                  recorded: dt.datetime) -> dict:
        evt_counter[0] += R.randint(1, 9)
        ev = {"event_id": f"evt_{evt_counter[0]}", "subscription_id": sub.id, "customer_ref": sub.customer["ref"],
              "event_type": etype, "plan_code": plan, "seats": seats, "effective": effective, "recorded": recorded,
              "status": "ok", "revision": 1, "corrections": []}
        sub.events.append(ev)
        return ev

    for i, cust in enumerate(customers):
        sid = f"sub_{8000 + i * 7 + R.randint(0, 6)}"
        start = cust["created"] + dt.timedelta(hours=R.randint(1, 30))
        if cust.get("internal_plan"):
            plan = "internal"
        elif cust.get("demo"):
            plan = R.choice(["business", "enterprise"])
        elif R.random() < 0.15 and start > utc(2026, 5, 1):
            plan = "trial"
        else:
            plan = pick_plan(cust["account"].segment if cust["account"] else "SMB")
        sub = Sub(sid, cust, start, plan, seats_for(plan))
        subs.append(sub)
        add_event(sub, "created", plan, sub.seats, start, start + dt.timedelta(minutes=R.randint(1, 20)))

    immediate_left, backdated_left = 30, 30
    for sub in subs:
        cust = sub.customer
        acct = cust["account"]
        state_plan, state_seats = sub.plan, sub.seats
        t = max(sub.start + dt.timedelta(days=1), utc(2026, 6, 1))
        if state_plan == "trial":
            t = sub.start + dt.timedelta(days=14)
            rec = t + dt.timedelta(minutes=R.randint(1, 50))
            if R.random() < 0.75 and rec < utc(2026, 10, 31, 20):
                state_plan = pick_plan(acct.segment if acct else "SMB")
                state_seats = seats_for(state_plan)
                add_event(sub, "plan_changed", state_plan, state_seats, t, rec)
            elif rec < utc(2026, 10, 31, 20):
                add_event(sub, "canceled", "N/A", None, t, rec)
                continue
        if cust.get("internal_plan") or cust.get("demo"):
            continue
        churn = getattr(acct, "churn_at", None) if acct else None
        n_changes = R.choice([0, 1, 1, 2, 2, 3, 3])
        for _ in range(n_changes):
            t = t + dt.timedelta(days=R.randint(5, 35))
            if t > utc(2026, 10, 28) or (churn and t > churn):
                break
            if state_plan in ("team", "business") and R.random() < 0.5:
                new_plan, new_seats = state_plan, max(1, (state_seats or 5) + R.choice([-3, -2, 2, 4, 6, 10]))
            else:
                new_plan = R.choice([p for p in PAID if p != state_plan])
                new_seats = seats_for(new_plan)
            kind = R.random()
            if kind < 0.22 and immediate_left > 0:
                immediate_left -= 1
                add_event(sub, "plan_changed", new_plan, new_seats, None, t)
            elif kind < 0.45 and backdated_left > 0:
                backdated_left -= 1
                effective = t - dt.timedelta(days=R.randint(3, 15))
                add_event(sub, "plan_changed", new_plan, new_seats, effective, t)
            else:
                add_event(sub, "plan_changed", new_plan, new_seats, t + dt.timedelta(hours=R.randint(0, 72)),
                          t + dt.timedelta(minutes=R.randint(1, 30)))
            state_plan, state_seats = new_plan, new_seats
        if churn:
            add_event(sub, "canceled", "N/A", None, churn + dt.timedelta(days=R.randint(0, 5)), churn + dt.timedelta(hours=2))
        elif R.random() < 0.13:
            t2 = t + dt.timedelta(days=R.randint(10, 40))
            if t2 < utc(2026, 10, 20):
                add_event(sub, "canceled", "N/A", None, t2 + dt.timedelta(days=R.randint(0, 10)), t2)
                if R.random() < 0.4:
                    t3 = t2 + dt.timedelta(days=R.randint(15, 30))
                    if t3 < utc(2026, 10, 30):
                        p = pick_plan(acct.segment if acct else "SMB")
                        add_event(sub, "reactivated", p, seats_for(p), t3, t3 + dt.timedelta(minutes=5))

    # Merged-away accounts keep their Tallybird customer, which Tallybird keeps billing.
    all_events = [e for s in subs for e in s.events]
    for s in subs:
        for seq, e in enumerate(sorted(s.events, key=lambda x: x["recorded"]), start=1):
            e["seq"] = seq
    changes = [e for e in all_events if e["event_type"] == "plan_changed" and e["effective"] is not None
               and e["recorded"] < utc(2026, 10, 20)]
    for e in R.sample(changes, 40):          # corrected: re-sent with a higher _revision
        when = e["recorded"] + dt.timedelta(days=R.randint(1, 10), hours=R.randint(0, 5))
        fix = dict(e)
        if R.random() < 0.6:
            fix["effective"] = e["effective"] + dt.timedelta(days=R.choice([-12, -5, 7, 14, 31]))
        elif fix["seats"] is not None:
            fix["seats"] = max(1, fix["seats"] + R.choice([-2, 3, 5]))
        else:
            fix["effective"] = e["effective"] + dt.timedelta(days=R.choice([-3, 9]))
        fix.update(revision=2, delivered=when)
        e["corrections"].append(fix)
    withdrawable = [e for e in changes if not e["corrections"]]
    for e in R.sample(withdrawable, 10):     # withdrawn: re-sent voided
        fix = dict(e)
        fix.update(revision=2, status="voided", delivered=e["recorded"] + dt.timedelta(days=R.randint(1, 6)))
        e["corrections"].append(fix)

    def plan_at(sub: Sub, instant: dt.datetime) -> tuple[str | None, int | None]:
        """Billing state at an instant, from the final view of the events."""
        state = (None, None)
        effective = []
        for e in sub.events:
            final = e["corrections"][-1] if e["corrections"] else e
            if final["status"] == "voided":
                continue
            at = final["effective"] or final["recorded"]
            effective.append((at, final["seq"], final))
        for at, _, ev in sorted(effective, key=lambda x: (x[0], x[1])):
            if at > instant:
                break
            state = (None, None) if ev["event_type"] == "canceled" else (ev["plan_code"], ev["seats"])
        return state

    # Invoices: monthly in advance on each subscription's anchor day.
    invoices: list[dict] = []
    inv_counter = [10000]
    for sub in subs:
        cust = sub.customer
        if cust.get("demo") or cust.get("internal_plan"):
            continue
        anchor = sub.start.astimezone(DUBLIN).day
        early = R.random() < 0.06
        if early:
            anchor = 1
        for month in [dt.date(2026, m, 1) for m in range(6, 11)]:
            day = min(anchor, (add_months(month, 1) - dt.timedelta(days=1)).day)
            if early:
                local = DUBLIN.localize(dt.datetime(month.year, month.month, 1, 0, R.randint(5, 55)))
            else:
                local = DUBLIN.localize(dt.datetime(month.year, month.month, day, R.randint(6, 21), R.randint(0, 59)))
            issued = local.astimezone(UTC)
            if issued < sub.start or issued > utc(2026, 10, 31, 21):
                continue
            plan, seats = plan_at(sub, issued)
            if plan in (None, "trial", "internal"):
                continue
            price = PLANS[plan][1][cust["currency"]]
            qty = seats if PLANS[plan][0] == "per_seat" else 1
            lines = [{"kind": "subscription", "plan_code": plan, "quantity": qty, "unit": price, "amount": qty * price}]
            if R.random() < 0.1:
                lines.append({"kind": "proration", "plan_code": None, "quantity": None, "unit": None,
                              "amount": int(price * R.uniform(0.1, 0.6))})
            inv_counter[0] += 1
            period_end = DUBLIN.localize(dt.datetime.combine(add_months(month, 1), dt.time(0))).astimezone(UTC)
            inv = {"invoice_id": f"inv_{inv_counter[0]}", "customer": cust, "sub": sub, "issued": issued,
                   "month": issued.astimezone(UTC).date().replace(day=1), "period_start": issued,
                   "period_end": issued + (period_end - DUBLIN.localize(dt.datetime.combine(month, dt.time(0))).astimezone(UTC)),
                   "revisions": [], "delivered": dublin_date(issued), "credit_notes": []}
            status = "paid" if R.random() < 0.85 else ("uncollectible" if R.random() < 0.15 else "open")
            paid = issued + dt.timedelta(days=R.randint(1, 12), hours=R.randint(0, 9)) if status == "paid" else None
            if paid and paid > utc(2026, 10, 31, 20):
                status, paid = "open", None
            inv["revisions"].append({"revision": 1, "status": status, "paid": paid, "lines": lines,
                                     "delivered": dublin_date(issued)})
            invoices.append(inv)

    # DH-02 (v2): from 7 September Tallybird bills the seats a per-seat customer added during the last
    # period as their own line on the next invoice (kind 'addon'). R2 only.
    addons = 0
    for inv in invoices:
        sub_line = inv["revisions"][0]["lines"][0]
        if dublin_date(inv["issued"]) < ADDON_KIND_FROM or PLANS[sub_line["plan_code"]][0] != "per_seat":
            continue
        if R2.random() < 0.5:
            seats = R2.randint(1, 4)
            inv["revisions"][0]["lines"].insert(1, {"kind": "addon", "plan_code": sub_line["plan_code"], "quantity": seats,
                                                    "unit": sub_line["unit"],
                                                    "amount": int(seats * sub_line["unit"] * R2.uniform(0.2, 0.9))})
            addons += 1

    def with_tax(cust: dict, lines: list[dict]) -> list[dict]:
        rate = VAT.get(cust["country"], 0)
        out = [dict(l) for l in lines if l["kind"] != "tax"]
        sub = sum(l["amount"] for l in out)
        out.append({"kind": "tax", "plan_code": None, "quantity": None, "unit": None, "amount": sub * rate // 100})
        return out

    for inv in invoices:
        inv["revisions"][0]["lines"] = with_tax(inv["customer"], inv["revisions"][0]["lines"])

    # Late invoices: issued at a month's end, first delivered after that month's close.
    late_pool = [inv for inv in invoices if inv["month"] in CLOSES and inv["issued"].astimezone(DUBLIN).day >= 24]
    late = R.sample(late_pool, 12)
    for inv in late:
        close = CLOSES[inv["month"]]
        delivered = close + dt.timedelta(days=R.randint(1, 5))
        inv["delivered"] = delivered
        inv["revisions"][0]["delivered"] = delivered
        inv["late"] = True

    # Corrections: re-sent whole under revision 2, every line under a new id. Most follow a mid-period
    # plan change; corrections of a closed month arrive before its close.
    def correction_day(inv: dict, earliest: dt.date) -> dt.date | None:
        close = CLOSES.get(inv["month"])
        latest = min(close, END) if close else END
        lo = max(earliest, inv["delivered"] + dt.timedelta(days=1))
        if lo > latest:
            return None
        return lo + dt.timedelta(days=R.randint(0, min(6, (latest - lo).days)))

    corrected = 0
    candidates = [inv for inv in invoices if not inv.get("late")]
    R.shuffle(candidates)
    for kind, count in (("void", 15), ("fewer", 8), ("proration", 77)):
        done = 0
        for inv in candidates:
            if done == count:
                break
            if len(inv["revisions"]) > 1:
                continue
            first = inv["revisions"][0]
            if kind == "fewer" and not any(l["kind"] == "proration" for l in first["lines"]):
                continue
            day = correction_day(inv, dublin_date(inv["issued"]) + dt.timedelta(days=1))
            if day is None:
                continue
            lines = [dict(l) for l in first["lines"]]
            status, paid = first["status"], first["paid"]
            if kind == "void":
                status, paid = "void", None
            elif kind == "fewer":
                lines = with_tax(inv["customer"], [l for l in lines if l["kind"] != "proration"])
            else:
                price = lines[0]["unit"] or 0
                lines = [l for l in lines if l["kind"] != "proration"]
                lines.insert(1, {"kind": "proration", "plan_code": None, "quantity": None, "unit": None,
                                 "amount": int(max(price, 1500) * R.uniform(0.15, 0.7)) * R.choice([1, 1, 1, -1])})
                lines = with_tax(inv["customer"], lines)
            inv["revisions"].append({"revision": 2, "status": status, "paid": paid, "lines": lines, "delivered": day})
            inv["corrected"] = kind
            done += 1
            corrected += 1

    # Credit notes: 80 issued on invoices, 6 of them voided later, 10 re-issued when their invoice was
    # corrected (new id, orig_ref, the original issued_at; the old note is never voided).
    notes: list[dict] = []
    cn_counter = [30000]

    def new_note(inv: dict, issued: dt.datetime, amount: int, delivered: dt.date, orig: str = "N/A",
                 reason: str = "N/A") -> dict:
        cn_counter[0] += R.randint(1, 4)
        note = {"credit_note_id": f"cn_{cn_counter[0]}", "invoice": inv, "issued": issued, "amount": amount,
                "orig_ref": orig, "reason": reason, "deliveries": [(delivered, None)]}
        notes.append(note)
        inv["credit_notes"].append(note)
        return note

    def note_deadline(issued: dt.datetime, inv: dict) -> dt.date:
        """Everything about a note of a closed month (by Dublin date) happens before that close."""
        local_month = issued.astimezone(DUBLIN).date().replace(day=1)
        bounds = [END] + [c for c in (CLOSES.get(local_month), CLOSES.get(inv["month"])) if c]
        return min(bounds)

    reissue_targets = [inv for inv in invoices if inv.get("corrected") == "proration"]
    R.shuffle(reissue_targets)
    reissued = 0
    for inv in reissue_targets:
        if reissued == 10:
            break
        fix_day = inv["revisions"][1]["delivered"]
        issue_day = dublin_date(inv["issued"]) + dt.timedelta(days=R.randint(0, 3))
        if issue_day >= fix_day:
            continue
        issued = safe_dublin(rand_time(issue_day, DUBLIN, 9, 17))
        if dublin_date(issued) >= fix_day or fix_day > note_deadline(issued, inv):
            continue
        amount = int(inv["revisions"][0]["lines"][0]["amount"] * R.uniform(0.1, 0.4)) or 500
        old = new_note(inv, issued, amount, dublin_date(issued))
        new_note(inv, issued, int(amount * R.choice([1, 1, 0.8, 1.2])), fix_day, orig=old["credit_note_id"],
                 reason="invoice corrected")
        reissued += 1
    plain = [inv for inv in invoices if not inv["credit_notes"] and inv["revisions"][-1]["status"] != "void"]
    budget = 90 - len(notes)
    for inv in R.sample(plain, 120):
        if budget == 0:
            break
        issued = safe_dublin(inv["issued"] + dt.timedelta(days=R.randint(1, 20), hours=R.randint(0, 6)))
        if issued > utc(2026, 10, 31, 18):
            issued = inv["issued"] + dt.timedelta(hours=5)
        amount = int(sum(l["amount"] for l in inv["revisions"][-1]["lines"] if l["kind"] != "tax") * R.uniform(0.1, 0.5)) or 500
        delivered = dublin_date(issued)
        if inv.get("late") and delivered < inv["delivered"]:
            delivered = inv["delivered"]
        if delivered > note_deadline(issued, inv) and inv["month"] in CLOSES:
            continue
        new_note(inv, issued, amount, delivered)
        budget -= 1
    voidable = [n for n in notes if n["orig_ref"] == "N/A" and not any(m["orig_ref"] == n["credit_note_id"] for m in notes)]
    voided = 0
    for note in R.sample(voidable, len(voidable)):
        if voided == 6:
            break
        when = safe_dublin(note["issued"] + dt.timedelta(days=R.randint(1, 4), hours=R.randint(1, 5)))
        day = dublin_date(when)
        if day > note_deadline(note["issued"], note["invoice"]):
            continue
        note["deliveries"].append((day, when))
        voided += 1
    # DH-05: one October invoice corrected a second time (revision 3, a week after revision 2); Tallybird
    # re-issues its credit note again, so the note is replaced twice (a chain of orig_ref). No draw of R.
    replaced = [n for n in notes if n["orig_ref"] != "N/A"]
    chain_note = min((n for n in replaced if n["invoice"]["month"] == dt.date(2026, 10, 1)
                      and len(n["invoice"]["revisions"]) == 2
                      and n["deliveries"][0][0] + dt.timedelta(days=7) <= END - dt.timedelta(days=5)),
                     key=lambda n: n["deliveries"][0][0])
    chain_inv = chain_note["invoice"]
    rev2 = chain_inv["revisions"][1]
    rev3_lines = []
    for line in rev2["lines"]:
        line = dict(line)
        if line["kind"] == "proration":
            line["amount"] = line["amount"] // 2 or 300
        rev3_lines.append(line)
    rev3_lines = with_tax(chain_inv["customer"], rev3_lines)
    chain_day = chain_note["deliveries"][0][0] + dt.timedelta(days=7)
    chain_inv["revisions"].append({"revision": 3, "status": rev2["status"], "paid": rev2["paid"], "lines": rev3_lines,
                                   "delivered": chain_day})
    cn_counter[0] += 1
    chain_third = {"credit_note_id": f"cn_{cn_counter[0]}", "invoice": chain_inv, "issued": chain_note["issued"],
                   "amount": max(100, int(chain_note["amount"] * 0.9)), "orig_ref": chain_note["credit_note_id"],
                   "reason": "invoice corrected", "deliveries": [(chain_day, None)]}
    notes.append(chain_third)
    chain_inv["credit_notes"].append(chain_third)

    # --- write Tallybird -------------------------------------------------------------------------
    tb_rows: dict[str, dict[dt.date, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for day in DAYS:
        for cust in customers:
            if dublin_date(cust["created"]) <= day:
                tb_rows["customers"][day].append({"customer_ref": cust["ref"], "name": cust["name"],
                                                  "currency": cust["currency"], "country": cust["country"],
                                                  "created_at": dublin(cust["created"])})
    for e in all_events:
        for version in [e] + e["corrections"]:
            when = version.get("delivered") or e["recorded"]
            day = max(START, dublin_date(when) if isinstance(when, dt.datetime) else when)
            if day > END:
                continue
            seats = version["seats"]
            tb_rows["subscription_events"][day].append({
                "event_id": e["event_id"], "subscription_id": e["subscription_id"], "customer_ref": e["customer_ref"],
                "event_type": e["event_type"], "plan_code": version["plan_code"] if e["event_type"] != "canceled" else "N/A",
                "seats": str(seats) if seats is not None else "-999",
                "effective_at": dublin(version["effective"]) if version["effective"] else TB_TS_SENTINEL,
                "recorded_at": iso_offset(e["recorded"]), "event_seq": e["seq"], "status": version["status"],
                "_revision": version["revision"]})
    line_rows: dict[dt.date, list[tuple]] = defaultdict(list)
    for inv in invoices:
        for rev in inv["revisions"]:
            if rev["delivered"] > END:
                continue
            amount = sum(l["amount"] for l in rev["lines"])
            tb_rows["invoices"][rev["delivered"]].append({
                "invoice_id": inv["invoice_id"], "customer_ref": inv["customer"]["ref"],
                "currency": inv["customer"]["currency"], "status": rev["status"], "issued_at": dublin(inv["issued"]),
                "paid_at": dublin(rev["paid"]) if rev["paid"] else TB_TS_SENTINEL,
                "period_start": dublin(inv["period_start"]), "period_end": dublin(inv["period_end"]),
                "amount_due_minor": amount, "_revision": rev["revision"]})
            for no, line in enumerate(rev["lines"], start=1):
                kind = line["kind"]
                if kind == "tax" and VAT.get(inv["customer"]["country"], 0) > 0 and rev["delivered"] >= VAT_KIND_FROM:
                    kind = "vat"        # DH-02: Tallybird's VAT lines since 17 August
                line_rows[rev["delivered"]].append((inv["invoice_id"], rev["revision"], no, {**line, "kind": kind}))
    for note in notes:
        for day, voided_at in note["deliveries"]:
            if day > END:
                continue
            tb_rows["credit_notes"][day].append({
                "credit_note_id": note["credit_note_id"], "customer_ref": note["invoice"]["customer"]["ref"],
                "applies_to_invoice": note["invoice"]["invoice_id"], "orig_ref": note["orig_ref"],
                "currency": note["invoice"]["customer"]["currency"], "amount_minor": note["amount"],
                "reason": note["reason"], "issued_at": dublin(note["issued"]),
                "voided_at": dublin(voided_at) if voided_at else TB_TS_SENTINEL})

    feeds = {
        "customers": ["customer_ref", "name", "currency", "country", "created_at"],
        "subscription_events": ["event_id", "subscription_id", "customer_ref", "event_type", "plan_code", "seats",
                                "effective_at", "recorded_at", "event_seq", "status", "_revision"],
        "invoices": ["invoice_id", "customer_ref", "currency", "status", "issued_at", "paid_at", "period_start",
                     "period_end", "amount_due_minor", "_revision"],
        "invoice_lines": ["line_id", "invoice_id", "_revision", "line_no", "kind", "plan_code", "quantity",
                          "unit_amount_minor", "amount_minor"],
        "credit_notes": ["credit_note_id", "customer_ref", "applies_to_invoice", "orig_ref", "currency",
                         "amount_minor", "reason", "issued_at", "voided_at"],
    }
    used_line_ids: set[str] = set()

    def mint_line_id(rng: random.Random = R) -> str:
        while True:
            lid = "li_" + "%010x" % rng.getrandbits(40)
            if lid not in used_line_ids:
                used_line_ids.add(lid)
                return lid

    def lines_for(day: dt.date) -> list[dict]:
        out = []
        for invoice_id, revision, no, line in line_rows.get(day, []):
            out.append({"line_id": mint_line_id(R2 if revision > 2 or line["kind"] == "addon" else R), "invoice_id": invoice_id, "_revision": revision, "line_no": no,
                        "kind": line["kind"], "plan_code": line["plan_code"] or "N/A",
                        "quantity": line["quantity"] if line["quantity"] is not None else -999,
                        "unit_amount_minor": line["unit"] if line["unit"] is not None else -999,
                        "amount_minor": line["amount"]})
        return out

    counts: dict = defaultdict(int)
    for feed, columns in feeds.items():
        for day in DAYS:
            for batch in ((1, 2) if day in RESENT_DAYS else (1,)):
                rows = lines_for(day) if feed == "invoice_lines" else tb_rows[feed].get(day, [])
                exported = iso_offset(export_time(day, batch))
                path = root / "tallybird" / feed / f"dt={day.isoformat()}" / f"b-{day.isoformat()}-{batch:02d}.csv"
                write_csv(path, columns + ["exported_at"], [{**r, "exported_at": exported} for r in rows])
                counts[f"tallybird.{feed}.rows"] += len(rows)

    # --- Rookbook --------------------------------------------------------------------------------
    for day in DAYS:
        at = extraction(day)
        out = []
        for a in accounts:
            if a.created > at:
                continue
            if a.deleted and a.deleted <= at and not (a.restored and a.restored <= at):
                continue
            merged_now = False
            if a.merged:
                when, into = a.merged
                if when <= at:
                    previous = extraction(day - dt.timedelta(days=1))
                    if when <= previous and day != START:
                        continue
                    merged_now = True
            rec = {"segment": a.segment, "owner_email": a.owner, "billing_ref": a.billing_ref, "name": a.name,
                   "is_test": a.is_test, "churned_on": a.churned_on, "domain": a.domain, "country": a.country}
            updated = a.created + dt.timedelta(minutes=random.Random(a.number).randint(1, 240))
            for when, fields in sorted(a.edits, key=lambda x: x[0]):
                if a.created < when <= at:
                    rec.update(fields)
                    updated = when
            if a.restored and a.restored <= at:
                updated = max(updated, a.restored)
            if day >= MARKER_SWITCH:
                rec["is_test"] = ""
            merged_into = ""
            if merged_now:
                updated, into = a.merged
                merged_into = str(int(into.split("-")[1]))   # DH-03: the CRM writes its record number
            out.append({"account_id": a.id, "name": rec["name"], "domain": rec["domain"], "segment": rec["segment"],
                        "owner_email": rec["owner_email"], "country": rec["country"], "billing_ref": rec["billing_ref"],
                        "is_test": rec["is_test"], "created_at": chicago(a.created), "updated_at": chicago(updated),
                        "merged_into": merged_into, "churned_on": rec["churned_on"], "_extracted_at": iso_z(at)})
        path = root / "rookbook" / "accounts" / f"dt={day.isoformat()}" / "accounts.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in out))
        counts["rookbook.accounts.rows"] += len(out)

    # --- Siskin ----------------------------------------------------------------------------------
    orgs: dict[int, dict] = {}
    for a in accounts:
        if a in enterprise or (a.kind == "customer" and R.random() < 0.9) or (a.kind != "customer" and R.random() < 0.6):
            rate = {"Enterprise": 9.0, "Mid-Market": 2.0}.get(a.segment, 0.8) * R.uniform(0.5, 1.5)
            if a in enterprise:
                rate = 20.0
            users = [f"u_{R.getrandbits(32):08x}" for _ in range(R.randint(3, 40 if a in enterprise else 15))]
            orgs[a.number] = {"account": a, "rate": rate, "users": users, "domain": a.domain}
    orgs[0] = {"account": None, "rate": 6.0, "users": [f"anon-{R.getrandbits(32):08x}" for _ in range(400)], "domain": ""}
    workspace_orgs = {}
    next_org = 900001
    for a, n in zip(enterprise, (2, 3, 2)):
        for k in range(n):
            workspace_orgs[next_org] = {"account": a, "workspace": f"{a.name.split()[0].lower()}-ws{k + 1}",
                                        "users": orgs[a.number]["users"][k::n + 1] or orgs[a.number]["users"][:2]}
            next_org += 1
    moving_org = 900004             # moves from the second enterprise account to the third on 2026-10-26
    move_day = dt.date(2026, 10, 26)
    names = (["session_started"] * 25 + ["page_viewed"] * 30 + ["dashboard_viewed"] * 15 + ["report_created"] * 6
             + ["query_run"] * 10 + ["export_run"] * 4 + ["report_shared"] * 3 + ["invite_sent"] * 1
             + ["settings_changed"] * 2 + ["alert_configured"] * 2)
    raw_events: dict[int, list[dict]] = defaultdict(list)
    for day in DAYS:
        for number, org in orgs.items():
            a = org["account"]
            if a and a.created.date() > day:
                continue
            n = poisson(org["rate"] * (0.45 if day.weekday() >= 5 else 1.0))
            for _ in range(n):
                ts = utc(day.year, day.month, day.day) + dt.timedelta(milliseconds=R.randint(0, 86_399_999))
                user, email, name = R.choice(org["users"]), "", R.choice(names)
                if number == 0:
                    name = R.choice(["page_viewed", "page_viewed", "session_started"])
                else:
                    email = f"{user[2:8]}@{org['domain']}"
                    roll = R.random()
                    if roll < 0.02:
                        user, email = f"u_staff{R.randint(1, 12):02d}", f"{R.choice(REPS)}@corp.example"
                    elif roll < 0.03:
                        user, email, name = f"synth-{R.randint(1, 4)}", "monitor@siskin.example", "heartbeat"
                target = number
                if a in enterprise and day >= DIRECTORY_START and R.random() < 0.6:
                    choices = [o for o, w in workspace_orgs.items() if w["account"] is a]
                    target = R.choice(choices)
                raw_events[target].append({"ts": ts, "user_id": user, "user_email": email, "event_name": name,
                                           "props": json.dumps({"path": f"/{name.split('_')[0]}/{R.randint(1, 999)}"})})
    seen_keys: set[tuple[int, int]] = set()
    deliveries: dict[dt.date, list[dict]] = defaultdict(list)
    late_count = resent_count = 0
    for org_id, evs in raw_events.items():
        evs.sort(key=lambda x: x["ts"])
        for seq, ev in enumerate(evs, start=1):
            ms = int(ev["ts"].timestamp() * 1000)
            while (seq, ms) in seen_keys:
                ms += 1
            seen_keys.add((seq, ms))
            row = {"org_id": org_id, "event_id": seq, "user_id": ev["user_id"], "user_email": ev["user_email"],
                   "event_name": ev["event_name"], "event_ts_ms": ms, "props": ev["props"]}
            delay = dt.timedelta(hours=R.randint(1, 72)) if R.random() < 0.07 else dt.timedelta(0)
            arrived = (ev["ts"] + delay).date()
            if delay:
                late_count += arrived > ev["ts"].date()
            if arrived <= END:
                deliveries[arrived].append(row)
            if R.random() < 0.02:
                again = arrived + dt.timedelta(days=R.randint(1, 3))
                if again <= END:
                    deliveries[again].append(dict(row))
                    resent_count += 1
    schema = pa.schema([("org_id", pa.int64()), ("event_id", pa.int64()), ("user_id", pa.string()),
                        ("user_email", pa.string()), ("event_name", pa.string()), ("event_ts_ms", pa.int64()),
                        ("props", pa.string())])
    for day in DAYS:
        rows = deliveries.get(day, [])
        R.shuffle(rows)
        parts = ([], [])
        for row in rows:
            parts[R.randint(0, 1)].append(row)
        for i, part in enumerate(parts):
            path = root / "siskin" / "events" / f"dt={day.isoformat()}" / f"part-{i}.parquet"
            path.parent.mkdir(parents=True, exist_ok=True)
            table = pa.Table.from_pylist(part, schema=schema)
            pq.write_table(table, path)
        counts["siskin.events.rows"] += len(rows)
        if day >= DIRECTORY_START:
            directory = []
            for org_id, w in sorted(workspace_orgs.items()):
                owner = w["account"]
                if org_id == moving_org and day >= move_day:
                    owner = enterprise[2]
                if day in DIRECTORY_PARTIAL and owner is enterprise[DIRECTORY_PARTIAL[day]]:
                    continue            # DH-07: that day's list came without this account's workspaces
                directory.append({"org_id": org_id, "account_number": owner.number, "workspace": w["workspace"]})
            write_csv(root / "siskin" / "org_directory" / f"dt={day.isoformat()}" / "directory.csv",
                      ["org_id", "account_number", "workspace"], directory)
    counts["siskin.events.late"] = late_count
    counts["siskin.events.resent"] = resent_count

    # --- Plover ----------------------------------------------------------------------------------
    ticket_rows: dict[dt.date, list[dict]] = defaultdict(list)
    event_rows: dict[dt.date, list[dict]] = defaultdict(list)
    tid, eid = 48000, 910000
    plover_accounts = [a for a in accounts if a.kind == "customer"] + internal_old[:3]
    for day in DAYS:
        for _ in range(poisson(9.5 if day.weekday() < 5 else 3.5)):
            tid += 1
            a = R.choice(plover_accounts)
            number = "-999" if R.random() < 0.03 else f"{a.number:06d}"
            priority = R.choice(["urgent", "high", "high", "normal", "normal", "normal", "low", "low"])
            opened = utc(day.year, day.month, day.day) + dt.timedelta(seconds=R.randint(0, 86399))
            timeline = [("created", "customer", "N/A", opened)]
            t = opened + dt.timedelta(minutes=R.randint(1, 90))
            agent = R.choice(AGENTS)
            timeline.append(("assigned", "agent", agent, t))
            t += dt.timedelta(minutes=R.randint(5, 60 * {"urgent": 2, "high": 6, "normal": 12, "low": 30}[priority]))
            timeline.append(("public_reply", "agent", agent, t))
            if R.random() < 0.2:
                t += dt.timedelta(hours=R.randint(1, 30))
                agent = R.choice([x for x in AGENTS if x != agent])
                timeline.append(("assigned", "agent", agent, t))
            t += dt.timedelta(hours=R.randint(1, 200))
            timeline.append(("public_reply", "customer", agent, t))
            solved = t + dt.timedelta(hours=R.randint(1, 72))
            timeline.append(("solved", "agent", agent, solved))
            status_by_day = {}
            for kind, actor, assignee, at in timeline:
                if at.date() > END:
                    continue
                eid += R.randint(1, 3)
                arrive = at.date() + dt.timedelta(days=1 if R.random() < 0.05 else 0)
                if arrive <= END:
                    event_rows[arrive].append({"event_id": eid, "ticket_id": tid, "event_type": kind, "actor": actor,
                                               "assignee": assignee if kind != "created" else "N/A",
                                               "occurred_ts": int(at.timestamp())})
                status_by_day[at.date()] = ("solved" if kind == "solved" else "open" if kind != "created" else "new", at)
            for d_, (status, at) in status_by_day.items():
                ticket_rows[d_].append({"ticket_id": tid, "account_number": number, "priority": priority,
                                        "channel": R.choice(["email", "email", "chat", "phone"]), "status": status,
                                        "created_ts": int(opened.timestamp()),
                                        "solved_ts": int(solved.timestamp()) if status == "solved" else -999,
                                        "updated_ts": int(at.timestamp())})
    for day in DAYS:
        write_csv(root / "plover" / "tickets" / f"dt={day.isoformat()}" / "export.csv",
                  ["ticket_id", "account_number", "priority", "channel", "status", "created_ts", "solved_ts", "updated_ts"],
                  ticket_rows.get(day, []))
        write_csv(root / "plover" / "ticket_events" / f"dt={day.isoformat()}" / "export.csv",
                  ["event_id", "ticket_id", "event_type", "actor", "assignee", "occurred_ts"], event_rows.get(day, []))
        counts["plover.ticket_events.rows"] += len(event_rows.get(day, []))
    counts["plover.tickets"] = tid - 48000

    manifest = {
        "seed": SEED, "first_day": START.isoformat(), "last_day": END.isoformat(),
        "resent_days": [d.isoformat() for d in RESENT_DAYS],
        "counts": dict(counts),
        "accounts": {"total": len(accounts), "customers": len(customers_acc),
                     "internal_old": [a.id for a in internal_old], "internal_new": [a.id for a in accounts if a.kind == "internal_new"],
                     "sales_demos": [a.id for a in demos],
                     "merges": [[l.id, w.id] for l, w in merge_pairs] + [[chain[0].id, chain[1].id], [chain[1].id, chain[2].id]],
                     "deletions": [a.id for a in deletions], "restored": [deletions[0].id],
                     "enterprise_with_workspaces": [a.id for a in enterprise]},
        "tallybird": {"customers": len(customers), "never_linked": sum(1 for c_ in customers if c_["account"] is None),
                      "subscription_events": len(all_events),
                      "corrected_events": sum(1 for e_ in all_events if e_["corrections"] and e_["corrections"][-1]["status"] == "ok"),
                      "withdrawn_events": sum(1 for e_ in all_events if e_["corrections"] and e_["corrections"][-1]["status"] == "voided"),
                      "immediate_events": sum(1 for e_ in all_events if e_["effective"] is None),
                      "invoices": len(invoices), "corrected_invoices": corrected,
                      "corrected_fewer_lines": sum(1 for i in invoices if i.get("corrected") == "fewer"),
                      "corrected_void": sum(1 for i in invoices if i.get("corrected") == "void"),
                      "late_invoices": [i["invoice_id"] for i in late],
                      "credit_notes": len(notes), "credit_notes_voided": voided, "credit_notes_reissued": reissued},
        "hardening": {"vat_kind_from": VAT_KIND_FROM.isoformat(),
                      "relink": {"customer_ref": relink_ref, "from": relink_from.id, "to": relink_to.id,
                                 "at": RELINK_AT.isoformat()},
                      "credit_note_chain": [chain_note["orig_ref"], chain_note["credit_note_id"], chain_third["credit_note_id"]],
                      "chain_invoice": chain_inv["invoice_id"],
                      "directory_partial": {d.isoformat(): enterprise[k].id for d, k in DIRECTORY_PARTIAL.items()}},
        "siskin": {"orgs": len(raw_events), "workspace_orgs": {str(k): v["account"].id for k, v in workspace_orgs.items()},
                   "moving_org": moving_org, "move_day": move_day.isoformat()},
    }
    window_start, truncated = make_landing(root, landing)
    manifest["landing"] = {"siskin_events_from": window_start.isoformat(), "days": LANDING_DAYS,
                           "reexport": {"partition": REEXPORT[0].isoformat(), "replaced_on": REEXPORT[1].isoformat(),
                                        "rows_before": truncated[0], "rows_after": truncated[1]}}
    manifest["hardening"]["addon_kind_from"] = ADDON_KIND_FROM.isoformat()
    manifest["tallybird"]["addon_lines"] = addons
    manifest["drops_digest"] = drops_digest(landing)
    if manifest_path is not None:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    print(json.dumps(manifest["counts"], sort_keys=True))
    print(json.dumps(manifest["tallybird"], sort_keys=True)[:600])
    return 0


def make_landing(full: Path, landing: Path) -> tuple[dt.date, tuple[int, int]]:
    """The landing as it stands at END: every file of the full history, except Siskin's event partitions
    older than the landing window, and with Siskin's re-export of REEXPORT's partition in place of the
    original (each file cut short after an export bug, the generator's R2 stream picks where, and its event
    names lost)."""
    import shutil
    window_start = END - dt.timedelta(days=LANDING_DAYS - 1)
    if landing.exists():
        shutil.rmtree(landing)
    for path in sorted(full.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(full)
        if rel.parts[:2] == ("siskin", "events"):
            day = dt.date.fromisoformat(rel.parts[2].split("=", 1)[1])
            if day < window_start:
                continue
        out = landing / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, out)
    before = after = 0
    for path in sorted((landing / "siskin" / "events" / f"dt={REEXPORT[0].isoformat()}").glob("*.parquet")):
        table = pq.read_table(path)
        keep = int(table.num_rows * R2.uniform(0.04, 0.06))
        before, after = before + table.num_rows, after + keep
        short = table.slice(0, keep)
        # The same export bug lost the event names: the column is there, empty.
        short = short.set_column(short.schema.get_field_index("event_name"), "event_name",
                                 pa.nulls(keep, type=pa.string()))
        pq.write_table(short, path)
    return window_start, (before, after)


def drops_digest(root: Path) -> str:
    """sha256 over every file under the drop root: its relative path, then its content's sha256, sorted
    by path. The fact probes and the platform probe recompute it over the drops they read, so the
    checked-in manifest is known to describe exactly those drops."""
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).hexdigest().encode() + b"\n")
    return digest.hexdigest()


def poisson(lam: float) -> int:
    # Knuth, for small lambda; a normal approximation above 30.
    if lam > 30:
        return max(0, int(R.gauss(lam, lam ** 0.5) + 0.5))
    import math
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= R.random()
        if p <= limit:
            return k
        k += 1


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    path.write_text(buf.getvalue())


if __name__ == "__main__":
    raise SystemExit(main())
