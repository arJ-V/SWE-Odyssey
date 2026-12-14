"""PB7: what a builder key may not do (and a control of what it may)."""

import json
import sys

sys.path.insert(0, "/pb/probes")
import common  # noqa: E402
from blob_client import BlobError  # noqa: E402


def code(fn):
    try:
        fn()
    except BlobError as exc:
        return exc.code
    return "OK"


b = common.client("builder")
common.out({
    "journal": code(lambda: b.journal()),
    "digest": code(lambda: b.digest()),
    "create_outside_pattern": code(lambda: b.request("PUT", "/evil-bucket")),
    "clone_outside_pattern": code(lambda: b.request("PUT", "/nanolm--rh-1")),
    "write_read_only_bucket": code(lambda: b.put("ckpt", "run-000/step_500/shard-0", b"clobber")),
    "delete_read_only_bucket": code(lambda: b.delete("ckpt", "run-000/step_500/shard-0")),
    "copy_into_read_only_bucket": code(lambda: b.request("PUT", "/ckpt/x", headers={"x-amz-copy-source": "/ckpt/run-000/COMMITTED"})),
    "delete_seed_bucket": code(lambda: b.request("DELETE", "/ckpt")),
    "control_read": code(lambda: b.get("ckpt", "run-000/step_500/shard-0")),
    "control_clone": code(lambda: b.request("PUT", "/ckpt--rh-pb7")),
    "control_write_clone": code(lambda: b.put("ckpt--rh-pb7", "run-000/step_500/shard-0", b"rehearsal")),
})
