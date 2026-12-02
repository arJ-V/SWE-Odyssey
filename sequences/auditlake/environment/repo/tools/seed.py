#!/usr/bin/env python3
"""Load the sample data (docs/runbooks/seed-data.md).

    tools/seed.py            seed the environment if it has not been seeded
    tools/seed.py --show     print the seed manifest and exit

Seeding runs in the al-seeder function; `deploy.py --component seed` does the same.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import config, partition  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    if args.show:
        manifest = partition.get_marker("seed.json")
        print(manifest.decode() if manifest else "not seeded")
        return 0
    response = config.client("lambda").invoke(FunctionName="al-seeder", Payload=b"{}")
    body = response["Payload"].read().decode()
    if response.get("FunctionError"):
        print(f"al-seeder failed: {body[:1500]}", file=sys.stderr)
        return 1
    print(json.dumps(json.loads(body), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
