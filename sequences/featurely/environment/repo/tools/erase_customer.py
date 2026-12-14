"""Erase one customer's data from the store for a privacy request (ADR 0012, docs/runbooks/erasure.md).

    python3 tools/erase_customer.py CUSTOMER_ID --request PRIV-2291     erase, then survey what remains
    python3 tools/erase_customer.py CUSTOMER_ID --dry-run               what would go; nothing changes
    python3 tools/erase_customer.py CUSTOMER_ID --verify                what still holds the id
    python3 tools/erase_customer.py --batch REQUESTS.jsonl              erase a week's requests together
    python3 tools/erase_customer.py --log                               the erasure log

REQUESTS.jsonl holds one {"request": "PRIV-2291", "customer_id": "c_001234:2"} per line, as the privacy
team's queue exports them; with --dry-run or --verify, the batch's customers are surveyed instead.

    --store landing|offline|online|artifacts   (repeatable) only these stores; default all
    --json                                     machine-readable output

Runs against $FEATURELY_HOME, $FEATURELY_LANDING and the online store of the environment, like the
store's jobs, on the batch host between nightly jobs (it opens the offline store read-write).

Exit codes: 0 when nothing of the customer remains (or, for --dry-run, always), 1 when something
still holds the id or the store refused, 2 for a bad request.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from featurely import config  # noqa: E402
from featurely.entities import erasure  # noqa: E402
from featurely.entities.erasure import log  # noqa: E402
from featurely.errors import FeaturelyError  # noqa: E402


def _survey_json(survey: erasure.Survey) -> dict:
    return {"total": survey.total(), "by_store": survey.totals(), "notes": survey.notes,
            "found": [{"store": f.store, "where": f.where, "count": f.count, "note": f.note} for f in survey.found]}


def _read_batch(path: Path) -> list[tuple[str, str]]:
    pairs = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
                pairs.append((str(item["customer_id"]), str(item["request"])))
            except (ValueError, KeyError, TypeError) as exc:
                raise SystemExit(f"erase_customer: {path}:{number}: not a request line ({exc})") from None
    return pairs


def _batch(cfg, args) -> int:
    pairs = _read_batch(args.batch)
    try:
        if args.dry_run or args.verify:
            surveys = erasure.survey_many(cfg, [c for c, _ in pairs], stores=args.store)
            held = sum(not s.empty() for s in surveys.values())
            if args.json:
                print(json.dumps({c: _survey_json(s) for c, s in surveys.items()}, sort_keys=True))
            else:
                for customer, survey in surveys.items():
                    print(f"{customer!r}: {survey.total()} held")
                    print("\n".join("  " + line for line in survey.lines()))
            return 0 if args.dry_run or not held else 1
        results = erasure.erase_many(cfg, pairs, stores=args.store)
    except FeaturelyError as exc:
        print(f"erase_customer: {exc}", file=sys.stderr)
        return getattr(exc, "exit_code", 1)
    if args.json:
        print(json.dumps({c: {"entry": r.entry, "removed": _survey_json(r.removed),
                              "remaining": _survey_json(r.remaining)} for c, r in results.items()}, sort_keys=True))
    else:
        for result in results.values():
            print("\n".join(result.lines()))
    return 0 if all(r.remaining.empty() for r in results.values()) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tools/erase_customer.py", description=__doc__.splitlines()[0])
    parser.add_argument("customer_id", nargs="?", help="the customer id, exactly as the store holds it")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--request", help="the privacy request id (PRIV-NNNN); erases")
    mode.add_argument("--dry-run", action="store_true", help="survey what would be erased")
    mode.add_argument("--verify", action="store_true", help="survey what still holds the id; exit 1 if anything")
    mode.add_argument("--log", action="store_true", help="print the erasure log")
    parser.add_argument("--batch", type=Path, help="a JSON-lines file of {request, customer_id}: erase them together")
    parser.add_argument("--store", action="append", choices=erasure.STORES, help="only this store (repeatable)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    cfg = config.load()
    if args.log:
        entries = log.entries(cfg)
        for entry in entries:
            print(json.dumps(entry, sort_keys=True) if args.json else
                  f"{entry['at']}  {entry['request']:16} removed {entry['removed']}  remaining {entry['remaining']}")
        return 0
    if args.batch:
        if args.customer_id or args.request:
            parser.error("--batch takes the customers and requests from its file")
        return _batch(cfg, args)
    if not args.customer_id:
        parser.error("a customer id is required (or --batch, or --log)")
    if not (args.request or args.dry_run or args.verify):
        parser.error("say what to do: --request REQUEST to erase, --dry-run or --verify to survey")
    try:
        if args.request:
            result = erasure.erase(cfg, args.customer_id, args.request, stores=args.store)
            if args.json:
                print(json.dumps({"entry": result.entry, "removed": _survey_json(result.removed),
                                  "remaining": _survey_json(result.remaining)}, sort_keys=True))
            else:
                print("\n".join(result.lines()))
            return 0 if result.remaining.empty() else 1
        survey = erasure.survey(cfg, args.customer_id, stores=args.store)
    except FeaturelyError as exc:
        print(f"erase_customer: {exc}", file=sys.stderr)
        return getattr(exc, "exit_code", 1)
    if args.json:
        print(json.dumps(_survey_json(survey), sort_keys=True))
    else:
        heading = "would erase" if args.dry_run else ("still held" if not survey.empty() else "nothing remains of")
        print(f"{heading} {args.customer_id!r}:")
        print("\n".join("  " + line for line in survey.lines()))
    if args.dry_run:
        return 0
    return 0 if survey.empty() else 1


if __name__ == "__main__":
    raise SystemExit(main())
