"""Verify a captured request from the command line.

    python -m relaysig --secret whsec_... --headers headers.txt --body body.json [--at UNIX]

headers.txt holds one "Name: value" per line, as a receiver logged them. Exit status 0 when the
request verifies, 1 with the reason when it does not.
"""

from __future__ import annotations

import argparse
import sys

from relaysig.verify import SignatureError, verify


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="relaysig", description="Verify a captured relaybox webhook request.")
    p.add_argument("--secret", action="append", required=True, help="an endpoint secret (repeat during a rotation)")
    p.add_argument("--headers", required=True, help='file of "Name: value" lines')
    p.add_argument("--body", required=True, help="the body as received")
    p.add_argument("--at", type=float, help="verify as of this Unix time (default: the timestamp in the request)")
    args = p.parse_args(argv)
    headers = []
    with open(args.headers, encoding="utf-8") as f:
        for line in f:
            name, sep, value = line.rstrip("\r\n").partition(":")
            if sep:
                headers.append((name.strip(), value.strip()))
    with open(args.body, "rb") as f:
        body = f.read()
    at = args.at
    if at is None:
        for name, value in headers:
            if name.lower() == "x-relay-signature":
                for part in value.split(","):
                    k, _, v = part.strip().partition("=")
                    if k == "t" and v.isdigit():
                        at = float(v)
    try:
        verify(headers, body, args.secret, now=at)
    except SignatureError as e:
        print("does not verify: %s" % e, file=sys.stderr)
        return 1
    print("verifies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
