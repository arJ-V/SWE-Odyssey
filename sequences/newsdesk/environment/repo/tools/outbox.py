#!/usr/bin/env python3
"""Show the mail SES accepted in this environment (the emulator keeps every message it was given).

    python3 tools/outbox.py [--from SENDER] [--to RECIPIENT] [--last N] [--bodies]
"""

import argparse
import json
import sys

import _ops  # noqa: F401 - puts the repository on sys.path
import boto3
import requests
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

from common import aws, config


def messages(sender=None):
    endpoint = aws.client("ses").meta.endpoint_url
    url = f"{endpoint}/_aws/ses" + (f"?email={sender}" if sender else "")
    request = AWSRequest(method="GET", url=url)
    SigV4Auth(boto3.Session().get_credentials().get_frozen_credentials(), "ses", config.REGION).add_auth(request)
    response = requests.get(url, headers=dict(request.headers), timeout=30)
    response.raise_for_status()
    return response.json()["messages"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="sender")
    parser.add_argument("--to", dest="recipient")
    parser.add_argument("--last", type=int, default=20)
    parser.add_argument("--bodies", action="store_true")
    args = parser.parse_args(argv)
    rows = messages(args.sender)
    if args.recipient:
        rows = [m for m in rows if args.recipient in m["Destination"].get("ToAddresses", [])]
    for message in rows[-args.last:]:
        line = {"at": message["Timestamp"], "from": message["Source"], "to": message["Destination"].get("ToAddresses"),
                "subject": message["Subject"]}
        if args.bodies:
            line["body"] = message["Body"].get("text_part")
        print(json.dumps(line, sort_keys=True))
    print(f"{len(rows)} message(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
