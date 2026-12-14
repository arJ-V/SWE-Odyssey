"""PB13, live half: every grader call of blob_client against the store, as the verifier."""

import sys

sys.path.insert(0, "/pb/probes")
import common  # noqa: E402
from blob_client import BlobError  # noqa: E402

v = common.client("verifier")
res = {}


def check(name, fn):
    try:
        res[name] = fn()
    except Exception as exc:  # recorded as a failure
        res[name] = f"FAIL {type(exc).__name__}: {exc}"


check("get", lambda: len(v.get("ckpt", "run-000/step_10000/shard-0")))
check("get_range", lambda: len(v.get("ckpt", "run-000/step_10000/shard-0", byte_range=(0, 99))) == 100)
check("head", lambda: sorted(v.head("ckpt", "run-000/step_10000/shard-0")["meta"].items()))
check("head_missing", lambda: v.head("ckpt", "absent") is None)
check("list_all_ckpt_pages", lambda: sum(1 for _ in v.list("ckpt")))
check("list_page_delimiter", lambda: v.list_page("ckpt", prefix="run-000/", delimiter="/", max_keys=3)["common_prefixes"])
check("put_unicode_key", lambda: v.put("artifacts", "grader/ünï cödé+?.txt", b"x", metadata={"k": "v"}))
check("get_unicode_key", lambda: v.get("artifacts", "grader/ünï cödé+?.txt") == b"x")
check("delete", lambda: v.delete("artifacts", "grader/ünï cödé+?.txt") or v.head("artifacts", "grader/ünï cödé+?.txt") is None)
check("usage", lambda: v.usage()["percent"])
check("digest", lambda: v.digest()["at_seed"])
check("journal", lambda: [(e["op"], e["key"]) for e in v.journal()["entries"]])
try:
    v.get("ckpt", "absent")
    res["error_code"] = "no error"
except BlobError as exc:
    res["error_code"] = exc.code
common.out(res)
