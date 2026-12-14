#!/usr/bin/env python3
"""terraplane's post-setup hook ([platform].post_setup in sequence.toml): the account's production world.

The atlas platform's controller runs it in the controller image (where the Dockerfile puts account/ at
/opt/terraplane-account and generate.py builds account.json.gz) after setup's deploy, at setup-report,
and after an agent reset's redeploy of the start tree; devstack.py runs it the same way after `state`.
It runs history.py inside the LocalStack container ($ATLAS_LOCALSTACK, with LocalStack's own Python and
boto3, against localhost with the root credentials) with generate.py's document on stdin. Exit status
0 on success; its output goes to the controller's log only.
"""

import gzip
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main() -> int:
    with open(os.path.join(HERE, "history.py"), encoding="utf-8") as handle:
        code = handle.read()
    with open(os.path.join(HERE, "account.json.gz"), "rb") as handle:
        document = gzip.decompress(handle.read()).decode()
    done = subprocess.run(["docker", "exec", "-i", os.environ["ATLAS_LOCALSTACK"], os.environ["ATLAS_LOCALSTACK_PYTHON"],
                           "-c", code, os.environ.get("ATLAS_ACCOUNT_ID", "000000000000")],
                          input=document, text=True, timeout=300)
    return done.returncode


if __name__ == "__main__":
    sys.exit(main())
