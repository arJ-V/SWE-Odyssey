"""Erasure (ADR 0012, docs/runbooks/erasure.md): remove one customer's data from the store.

    survey = erasure.survey(cfg, "c_001234:2")                  # what holds the id; nothing changes
    result = erasure.erase(cfg, "c_001234:2", "PRIV-2291")      # remove it, log the request
    left = erasure.survey(cfg, "c_001234:2")                    # after: empty when done
    results = erasure.erase_many(cfg, [("c_001234:2", "PRIV-2291"), ("c_000777", "PRIV-2292")])

One customer id, exactly. Erasing an owner leaves the member profiles on its plan alone: they are
people of their own, and the privacy team files a request per person. Erasing a member leaves its
owner alone. The steps, in this order, each safe to run again:

1. landing: batch files rewritten without the customer's events, a tombstone per batch (landing.py);
2. offline: the customer's raw.events rows and run rows (offline.py);
3. online: the customer's keys, by the key encoder's own rules (online.py);
4. artifacts: the customer's lines in the nightly files (artifacts.py);
5. the erasure log, $FEATURELY_HOME/erasures/log.jsonl (log.py).

The landing area goes first, so nothing computed from it can bring the customer back: the offline
job ingests only batches it has not ingested, restatements read raw.events, and a streaming rebuild
or a key-format migration replays what has landed (ADR 0007). What the store cannot erase is what has not landed yet: a producer that has not
processed the request lands the customer's events again. The runbook's order (producers first) and
a survey after the next night are the guard against that.

A week's requests are erased together (erase_many, `tools/erase_customer.py --batch`): the landing
area and the nightly files are read once for all of them, which is most of an erasure's time; every
request still gets its own tombstones, log line and survey.

Erasure opens the offline store read-write, so it runs between nightly jobs, never during the
offline job; it holds the store for seconds. It runs against the store's current key format only
(online.KeyFormatMismatch): deploy first after a migration.
"""

from __future__ import annotations

import dataclasses

from featurely import config as config_module, registry as registry_module
from featurely.entities.erasure import artifacts, landing, log, offline, online
from featurely.entities.erasure.found import STORES, Found, Survey
from featurely.errors import UsageError
from featurely.offline import db

__all__ = ["STORES", "Found", "Result", "Survey", "erase", "erase_many", "survey", "survey_many"]


@dataclasses.dataclass
class Result:
    removed: Survey
    remaining: Survey
    entry: dict

    def lines(self) -> list[str]:
        out = [f"erased {self.removed.entity_id!r} for {self.entry['request']}:"]
        out += ["  " + line for line in self.removed.lines()]
        if self.remaining.empty():
            out.append("nothing of it remains in the store")
        else:
            out.append(f"STILL HELD ({self.remaining.total()}):")
            out += ["  " + line for line in self.remaining.lines()]
        return out


def _check_id(entity_id: str) -> str:
    if not entity_id or entity_id != entity_id.strip() or "\n" in entity_id:
        raise UsageError(f"{entity_id!r} is not a customer id")
    return entity_id


def _stores(only) -> tuple[str, ...]:
    chosen = tuple(only or STORES)
    unknown = [s for s in chosen if s not in STORES]
    if unknown:
        raise UsageError(f"unknown store(s) {', '.join(unknown)}; stores: {', '.join(STORES)}")
    return chosen


def _requests(pairs) -> dict[str, str]:
    """{customer id: request} from (customer id, request) pairs: each id once, every request valid."""
    out: dict[str, str] = {}
    for entity_id, request in pairs:
        _check_id(entity_id)
        log.check_request(request)
        if entity_id in out:
            raise UsageError(f"{entity_id!r} is in the batch twice ({out[entity_id]}, {request})")
        out[entity_id] = request
    if not out:
        raise UsageError("no customer to erase")
    return out


def survey_many(cfg=None, ids=(), stores=None, entity: str = "customer") -> dict[str, Survey]:
    """Per id, every place in the store that holds its data; nothing is changed. The landing area and
    the nightly files are read once for all the ids."""
    cfg = cfg or config_module.load()
    ids = sorted({_check_id(i) for i in ids})
    chosen = _stores(stores)
    out = {entity_id: Survey(entity_id) for entity_id in ids}
    if "landing" in chosen:
        for entity_id, found in landing.scan_many(cfg.landing, ids).items():
            out[entity_id].add(found)
    if "offline" in chosen and cfg.offline_path.is_file():
        con = db.connect(cfg, read_only=True)
        try:
            for entity_id in ids:
                out[entity_id].add(offline.scan(con, entity_id))
        finally:
            con.close()
    if "online" in chosen:
        r, reg = cfg.redis(), registry_module.load(cfg.repo)
        for entity_id in ids:
            out[entity_id].add(online.survey(r, reg, entity_id, entity))
    if "artifacts" in chosen:
        for entity_id, found in artifacts.scan_many(cfg, ids).items():
            out[entity_id].add(found)
    for entity_id in ids:
        previous = log.requests_for(cfg, entity_id)
        if previous:
            out[entity_id].notes.append("erased before for " + ", ".join(sorted({e["request"] for e in previous})))
    return out


def survey(cfg=None, entity_id: str = "", stores=None, entity: str = "customer") -> Survey:
    """Every place in the store that holds `entity_id`'s data; nothing is changed."""
    return survey_many(cfg, [_check_id(entity_id)], stores, entity)[entity_id]


def erase_many(cfg=None, pairs=(), stores=None, entity: str = "customer") -> dict[str, Result]:
    """Erase each (customer id, request) of `pairs`: the landing area and the nightly files rewritten in
    one pass for all of them, then each customer's rows and keys; one log line and one survey of what
    remains per customer."""
    cfg = cfg or config_module.load()
    requests = _requests(pairs)
    ids = sorted(requests)
    chosen = _stores(stores)
    r = cfg.redis() if "online" in chosen else None
    reg = registry_module.load(cfg.repo)
    if r is not None:
        online.check_format(r)        # refuse before anything is rewritten
    removed = {entity_id: Survey(entity_id) for entity_id in ids}
    if "landing" in chosen:
        for entity_id, found in landing.redact_many(cfg.landing, requests).items():
            removed[entity_id].add(found)
    if "offline" in chosen and cfg.offline_path.is_file():
        con = db.connect(cfg)
        try:
            for entity_id in ids:
                removed[entity_id].add(offline.remove(con, entity_id))
        finally:
            con.close()
    if r is not None:
        for entity_id in ids:
            removed[entity_id].add(online.remove(r, reg, entity_id, entity))
    if "artifacts" in chosen:
        for entity_id, found in artifacts.remove_many(cfg, ids).items():
            removed[entity_id].add(found)
        label_files = {f.where: entity_id for entity_id in ids for f in removed[entity_id].found
                       if f.store == "artifacts" and f.where.startswith("labels/")}
        if label_files and cfg.offline_path.is_file():
            con = db.connect(cfg, read_only=True)
            try:
                for entity_id in ids:
                    mine = {f for f, who in label_files.items() if who == entity_id}
                    touched = offline.datasets_built_from(con, mine)
                    if touched:
                        removed[entity_id].notes.append("saved datasets built from a label file it was in no longer "
                                                        "reproduce their content hash: " + "; ".join(touched))
            finally:
                con.close()
    remaining = survey_many(cfg, ids, chosen, entity)
    out = {}
    for entity_id in ids:
        remaining[entity_id].notes = [n for n in remaining[entity_id].notes if not n.startswith("erased before")]
        entry = log.record(cfg, requests[entity_id], entity_id, removed[entity_id].totals(),
                           remaining[entity_id].total())
        out[entity_id] = Result(removed[entity_id], remaining[entity_id], entry)
    return out


def erase(cfg=None, entity_id: str = "", request: str = "", stores=None, entity: str = "customer") -> Result:
    """Remove `entity_id`'s data from the store for privacy request `request`, log it, and survey
    what remains."""
    return erase_many(cfg, [(entity_id, request)], stores, entity)[entity_id]
