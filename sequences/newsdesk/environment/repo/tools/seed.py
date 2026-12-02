#!/usr/bin/env python3
"""Load the seed archive (seed/history.json, seed/subscribers.json) into a fresh environment.

    python3 tools/seed.py            load once; a second run does nothing
    python3 tools/seed.py --status   say whether the archive is loaded

The archive is a list of ArticlePublished events in the order they happened. Loading it stores
the articles through the content service and hands the same events to the renderer and the
indexer, so pages, the manifest and the search index come out as they would have in production.
The deploy component `seed` calls seed() too.
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import _ops
from common import config

SEED = _ops.REPO / "seed"
BATCH = 15
LANES = 3           # articles are split over lanes that load side by side, each lane in order


def as_records(events):
    return {"Records": [{"messageId": f"seed-{n}", "body": json.dumps(event), "eventSource": "aws:sqs"}
                        for n, event in enumerate(events)]}


def seed(log=print, after_import=None):
    """Load the archive unless it is loaded already. Returns True when it loaded something.
    after_import: called once the articles are stored and before their events are replayed
    (for data fixes that have to be in place before anything is rendered)."""
    if _ops.admin(config.CONTENT_FUNCTION, "seed_status")["seeded"]:
        log("seed archive already loaded")
        return False
    history = json.loads((SEED / "history.json").read_text())
    subscribers = json.loads((SEED / "subscribers.json").read_text())
    started = time.monotonic()
    for start in range(0, len(history), 2 * BATCH):
        _ops.admin(config.CONTENT_FUNCTION, "import", events=history[start:start + 2 * BATCH])
    log(f"seed: articles stored after {time.monotonic() - started:.1f}s")
    if after_import is not None:
        after_import()

    def replay(function, events):
        # In order: a later revision of an article must reach the consumer after the earlier ones.
        for start in range(0, len(events), BATCH):
            _ops.invoke(function, as_records(events[start:start + BATCH]))

    lanes = [[e for e in history if int(e["article_id"], 16) % LANES == lane] for lane in range(LANES)]
    with ThreadPoolExecutor(max_workers=2 * LANES) as pool:
        jobs = [pool.submit(replay, function, lane) for lane in lanes
                for function in (config.RENDERER_FUNCTION, config.INDEXER_FUNCTION)]
        for job in jobs:
            job.result()
    log(f"seed: pages and search index built after {time.monotonic() - started:.1f}s")
    _ops.admin(config.CONTENT_FUNCTION, "subscribers", subscribers=subscribers)
    _ops.admin(config.CONTENT_FUNCTION, "seed_status", mark=True)
    log(f"seed archive loaded: {len(history)} publish events, {len(subscribers)} subscribers")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args(argv)
    if args.status:
        print(json.dumps(_ops.admin(config.CONTENT_FUNCTION, "seed_status")))
        return 0
    seed()
    return 0


if __name__ == "__main__":
    sys.exit(main())
