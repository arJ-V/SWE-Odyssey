"""Land a batch in the landing area the way the upstream services do (docs/landing.md).

    python3 tools/land_batch.py --source orders events.jsonl [--batch-id ID] [--landed-at ISO] [--seq N]

Copies the events (JSON lines) to <landing>/<source>/batches/<batch_id>.jsonl and appends one line to
the source's manifest: the next seq (or --seq, to redeliver), and landed_at = the house clock (or
--landed-at). landed_at may not go back down the manifest. The landing area is $FEATURELY_LANDING
(default $FEATURELY_HOME/landing).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from featurely import clock, config, landing  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True, choices=landing.SOURCES)
    parser.add_argument("events", help="a file of events, one JSON object per line")
    parser.add_argument("--batch-id")
    parser.add_argument("--landed-at", help="ISO-8601 with Z (default: now, by featurely.clock)")
    parser.add_argument("--seq", type=int, help="the producer's seq (default: the next one)")
    args = parser.parse_args(argv)

    cfg = config.load()
    events = [json.loads(line) for line in Path(args.events).read_text(encoding="utf-8").splitlines() if line.strip()]
    lines = landing.read_manifest(cfg.landing, args.source)
    landed = clock.parse(args.landed_at) if args.landed_at else clock.now()
    landed_ms = clock.to_ms(landed)
    if lines and landed_ms < lines[-1].landed_at:
        parser.error(f"landed_at {clock.iso(landed)} is before the manifest's last line "
                     f"({clock.iso(clock.from_ms(lines[-1].landed_at))})")
    batch_id = args.batch_id or f"{args.source}-manual-{landed:%Y%m%d-%H%M%S}"
    seq = args.seq if args.seq is not None else max([l.seq for l in lines], default=0) + 1
    target = landing.batch_path(cfg.landing, args.source, batch_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        shutil.copyfile(args.events, target)
    with open(landing.manifest_path(cfg.landing, args.source), "a", encoding="utf-8") as out:
        out.write(json.dumps({"batch_id": batch_id, "events": len(events), "landed_at": landed_ms, "seq": seq},
                             sort_keys=True) + "\n")
    print(f"landed {args.source} batch {batch_id} (seq {seq}, {len(events)} events) at {clock.iso(landed)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
