#!/usr/bin/env python3
"""Hand a consumer a content event directly, the way its queue would: for reproducing what a
consumer does with a particular event (an old revision, a duplicate, a malformed message).

    python3 tools/replay_event.py <consumer> --article <article_id> [--revision N] [--times K]
    python3 tools/replay_event.py <consumer> --file event.json

<consumer> is renderer, indexer or mailer. With --article the event is rebuilt from the article's
live revision; --revision overrides the revision number the event claims. With --file the event
is taken from a JSON file as is. The consumer function is invoked synchronously with one SQS
record per event and its answer is printed.
"""

import argparse
import json
import sys

import _ops
from common import config, events, store, timeutil

CONSUMERS = {"renderer": config.RENDERER_FUNCTION, "indexer": config.INDEXER_FUNCTION, "mailer": config.MAILER_FUNCTION}


def event_for(article_id, revision=None):
    article = store.get_article(article_id)
    if article is None or not article.get("live"):
        raise SystemExit(f"{article_id} has no live revision")
    document = dict(article["live"])
    if revision is not None:
        document["revision"] = revision
    return {"event": events.PUBLISHED, "article_id": article_id, "revision": document["revision"],
            "section": document["section"], "emitted_at": timeutil.now_iso(), "article": document}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("consumer", choices=sorted(CONSUMERS))
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--article")
    source.add_argument("--file")
    parser.add_argument("--revision", type=int)
    parser.add_argument("--times", type=int, default=1)
    args = parser.parse_args(argv)
    event = json.loads(open(args.file).read()) if args.file else event_for(args.article, args.revision)
    records = [{"messageId": f"replay-{n}", "body": json.dumps(event), "eventSource": "aws:sqs"} for n in range(args.times)]
    print(json.dumps(_ops.invoke(CONSUMERS[args.consumer], {"Records": records}), indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
