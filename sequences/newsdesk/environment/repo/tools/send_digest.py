#!/usr/bin/env python3
"""Send (or preview) a section's newsletter digest.

    python3 tools/send_digest.py <section>             send the digest to the section's subscribers
    python3 tools/send_digest.py <section> --preview   show what the next digest would contain

In production the hourly scheduler triggers the send; this is the same operation by hand.
"""

import argparse
import json
import sys

import _ops
from common import config


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("section")
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args(argv)
    result = _ops.admin(config.MAILER_FUNCTION, "digest_preview" if args.preview else "digest", section=args.section)
    print(json.dumps(result, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
