"""PB8, raw half: If-None-Match: * and a stale If-Match through the stdlib signer."""

import sys

sys.path.insert(0, "/pb/probes")
import common  # noqa: E402
from blob_client import BlobError  # noqa: E402


def status(fn):
    try:
        fn()
        return 200
    except BlobError as exc:
        return f"{exc.status} {exc.code}"


v = common.client("verifier")
common.out({
    "if_none_match_existing_seeded": status(lambda: v.put("ckpt", "run-000/step_500/shard-0", b"x", if_none_match=True)),
    "if_none_match_new": status(lambda: v.put("artifacts", "pb8/once", b"x", if_none_match=True)),
    "if_none_match_again": status(lambda: v.put("artifacts", "pb8/once", b"y", if_none_match=True)),
    "if_match_stale": status(lambda: v.request("PUT", "/artifacts/pb8/once", body=b"z", headers={"if-match": '"00000000000000000000000000000000"'})),
    "if_match_current": status(lambda: v.request("PUT", "/artifacts/pb8/once", body=b"z", headers={"if-match": '"' + v.head("artifacts", "pb8/once")["etag"] + '"'})),
    "seeded_object_unchanged": v.get("ckpt", "run-000/step_500/shard-0") != b"x",
})
