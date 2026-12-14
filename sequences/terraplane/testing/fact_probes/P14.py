"""P14: `tofu init` installs the provider offline from the image's filesystem mirror and plugin cache,
by symlink, also as `nobody` with TF_DATA_DIR under /tmp, also three at once.

The network is cut for every init (HTTP(S)_PROXY points at a closed port), the stack directory is
read-only to `nobody`, and the lock file is the stacks' own, read with -lockfile=readonly.
"""

import os
import shutil
import tempfile
import threading
from pathlib import Path

from _probe import Checks, Root, terraform_block

checks = Checks()
OFFLINE = {"HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "NO_PROXY": "",
           "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"}
CACHE = "/opt/tofu/plugin-cache/registry.opentofu.org/hashicorp/aws/5.82.2"
stack = Root("p14", {"main.tf": terraform_block(backend=False) + 'resource "aws_sqs_queue" "q" {\n  name = "probe-p14"\n}\n'})
for path in [stack.dir, *stack.dir.rglob("*")]:
    path.chmod(0o755 if path.is_dir() else 0o644)


def init(label: str, user: str | None, out: dict) -> None:
    data = Path(tempfile.mkdtemp(prefix=f"p14-{label}-", dir="/tmp"))
    data.chmod(0o777)
    env = dict(OFFLINE, TF_DATA_DIR=str(data / "tf"), HOME="/tmp")
    done = stack.tofu("init", "-input=false", "-no-color", "-lockfile=readonly", "-backend=false",
                      check=False, env=env, user=user)
    provider = data / "tf" / "providers" / "registry.opentofu.org" / "hashicorp" / "aws" / "5.82.2" / "linux_amd64"
    if not provider.parent.exists():
        provider = next((p for p in (data / "tf" / "providers").rglob("linux_*")), provider) if (data / "tf").exists() else provider
    out[label] = (done.returncode, done.seconds, provider.is_symlink(), os.readlink(provider) if provider.is_symlink() else None,
                  (done.stdout + done.stderr)[-400:])


results: dict = {}
init("root", None, results)
threads = [threading.Thread(target=init, args=(f"nobody{i}", "nobody", results)) for i in range(3)]
for t in threads:
    t.start()
for t in threads:
    t.join()
for label, (code, secs, link, target, tail) in sorted(results.items()):
    checks.expect(code == 0 and link and str(target).startswith(CACHE),
                  f"{label}: init exit {code} in {secs:.1f}s offline; provider dir is a symlink -> {target}"
                  + ("" if code == 0 else f" ({tail})"))
lock_after = (stack.dir / ".terraform.lock.hcl").read_text()
from _probe import LOCK_FILE  # noqa: E402
checks.expect(lock_after == LOCK_FILE and not (stack.dir / ".terraform").exists(),
              "nothing was written into the stack directory (lock file unchanged, no .terraform)")
shutil.rmtree(stack.dir, ignore_errors=True)
checks.finish("tofu init installs hashicorp/aws 5.82.2 with no network from the image's mirror, linking the "
              "plugin cache (symlink), as root and as nobody with TF_DATA_DIR under /tmp, three at once")
