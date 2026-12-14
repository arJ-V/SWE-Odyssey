"""Customer care's account cards: `featctl run care_card --date YYYY-MM-DD [--account ID] [--calls]`
(job care-card).

Reads the account rows of the card's input spec (card.yaml, models/specs/) for the day through the
scoring framework, applies customer care's talking points (models/rules/care_flags.yaml) and writes
$FEATURELY_HOME/reports/care_card/<YYYYMMDD>.jsonl: one card per account, sorted by the owner's id
(consumers/care_card/card.py). `--account ID` prints that account's card instead of writing the
file; `--calls` prints the accounts to call, most talking points first. Care's agents open the card
from the support console when an owner calls.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

from consumers.care_card import card as card_module
from featurely import config, entities, registry
from featurely.errors import FeaturelyError
from featurely.scoring import jobs, models, sources, spec as spec_module
from featurely.sdk import FeatureClient

CONSUMER = "care_card"


def plans_on_record(client, views, directory) -> dict[str, list[str]]:
    """{owner: member profiles on the plan} for the profiles with features in `views` (test accounts
    never), by the accounts as known now."""
    profiles = {e for view in views for e in client.entities(view)
                if client.registry.id_kind("customer", e) != "test"}
    return directory.accounts(profiles)


def build(cfg, day: dt.date, *, client=None, directory=None) -> list[dict]:
    """Every account's card for `day`; `client` and `directory` are for tests (default: the SDK and
    the accounts as known now)."""
    conf = card_module.config()
    reg = registry.load(cfg.repo)
    spec = spec_module.load(cfg.repo, conf.spec, reg)
    spec_module.check_declared(spec, CONSUMER, reg)
    pack = models.load(cfg.repo, conf.pack)
    card_module.check(conf, spec, pack)
    directory = directory if directory is not None else entities.load(cfg)
    frame = sources.read(cfg, spec, day, client=client, directory=directory)
    plans = plans_on_record(client if client is not None else FeatureClient(cfg), conf.views, directory)
    return card_module.cards(conf, frame, pack, plans)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run care_card")
    parser.add_argument("--date", required=True, help="the cards' day, YYYY-MM-DD")
    parser.add_argument("--account", help="print this owner's card instead of writing the file")
    parser.add_argument("--calls", action="store_true", help="print the accounts to call instead")
    args = parser.parse_args(argv)
    day = dt.date.fromisoformat(args.date)
    cfg = config.load()
    try:
        cards = build(cfg, day)
    except FeaturelyError as exc:
        print(f"care_card: {exc}", file=sys.stderr)
        return 1
    if args.account:
        found = [c for c in cards if c["customer_id"] == args.account]
        if not found:
            print(f"care_card: no card for {args.account} (an owner's id; a member's card is its owner's)",
                  file=sys.stderr)
            return 1
        print(json.dumps(found[0], indent=2))
        return 0
    if args.calls:
        for c in card_module.calls(cards):
            print(f"{c['customer_id']}  {', '.join(c['talking_points'])}")
        return 0
    out = cfg.home / "reports" / "care_card" / f"{day:%Y%m%d}.jsonl"
    jobs.write(out, cards)
    print(f"care_card: {len(cards)} card(s) -> {out}")
    return 0
