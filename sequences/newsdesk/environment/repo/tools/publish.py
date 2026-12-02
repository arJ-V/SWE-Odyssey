#!/usr/bin/env python3
"""Create, edit and publish articles through ContentAPI, the way the newsroom's editor does.

    python3 tools/publish.py new --section world --title "..." --body "..." [--summary ...] [--author ...]
                                 [--tag breaking --tag markets] [--draft]
    python3 tools/publish.py edit <article_id> [--title ...] [--body ...] [--summary ...] [--tag ...] [--draft]
    python3 tools/publish.py publish <article_id>
    python3 tools/publish.py unpublish <article_id>
    python3 tools/publish.py get <article_id>
    python3 tools/publish.py search <words...>

`new` and `edit` publish the saved revision unless --draft is given. Every command prints the
API's answer as JSON and exits non-zero when the API refused.
"""

import argparse
import json
import sys

import _ops


def show(status, body):
    print(json.dumps(body, indent=1, sort_keys=True))
    return 0 if status < 400 else 1


def fields_of(args):
    fields = {name: getattr(args, name) for name in ("section", "title", "body", "summary", "author")
              if getattr(args, name, None) is not None}
    if args.tag:
        fields["tags"] = args.tag
    return fields


def save(args):
    if args.cmd == "new":
        status, body = _ops.api("POST", "/articles", fields_of(args))
    else:
        status, body = _ops.api("PUT", f"/articles/{args.article_id}", fields_of(args))
    if status >= 400 or args.draft:
        return show(status, body)
    return show(*_ops.api("POST", f"/articles/{body['article_id']}/publish"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("new", "edit"):
        p = sub.add_parser(name)
        if name == "edit":
            p.add_argument("article_id")
        else:
            p.add_argument("--section", required=True)
        p.add_argument("--title", required=name == "new")
        p.add_argument("--body", required=name == "new")
        p.add_argument("--summary")
        p.add_argument("--author")
        p.add_argument("--tag", action="append")
        p.add_argument("--draft", action="store_true", help="save without publishing")
    for name in ("publish", "unpublish", "get"):
        sub.add_parser(name).add_argument("article_id")
    sub.add_parser("search").add_argument("words", nargs="+")
    args = parser.parse_args(argv)

    if args.cmd in ("new", "edit"):
        return save(args)
    if args.cmd == "get":
        return show(*_ops.api("GET", f"/articles/{args.article_id}"))
    if args.cmd == "search":
        return show(*_ops.api("GET", "/search?q=" + "+".join(args.words)))
    return show(*_ops.api("POST", f"/articles/{args.article_id}/{args.cmd}"))


if __name__ == "__main__":
    sys.exit(main())
