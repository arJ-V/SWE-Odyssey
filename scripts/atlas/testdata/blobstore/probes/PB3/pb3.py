"""PB3, run with the minio venv's python: `state` prints the full state (every object read);
`mutate N` applies N random mutations of every kind (puts, overwrites, deletes, multi-deletes,
copies, multipart uploads, a clone) through minio-py."""

import io
import random
import sys

sys.path.insert(0, "/pb/probes")
from minio import Minio  # noqa: E402
from minio.commonconfig import CopySource  # noqa: E402
from minio.deleteobjects import DeleteObject  # noqa: E402

import common  # noqa: E402

c = common.client()
if sys.argv[1] == "state":
    s = common.state(c)
    s["digest"] = c.digest()
    common.out(s)
    sys.exit(0)

n = int(sys.argv[2])
m = Minio("blob:9000", access_key=c.access_key, secret_key=c.secret_key, secure=False)
rng = random.Random(500)
seeded = [o["key"] for o in c.list("ckpt", prefix="run-00")][:300] + [o["key"] for o in c.list("nanolm", prefix="raw/")][:200]
counts = {}
alive = set(seeded)  # seeded keys not deleted yet (copies need an existing source)


def where(k):
    return "ckpt" if k.startswith("run-") else "nanolm"


for i in range(n):
    op = "clone" if i == n // 2 else rng.choice(["put", "overwrite", "delete", "multidelete", "copy", "multipart"])
    if op == "clone":
        m.make_bucket("ckpt--rh-pb3")
        m.put_object("ckpt--rh-pb3", "run-000/step_500/shard-0", io.BytesIO(b"rehearsal"), 9)
    elif op == "put":
        data = rng.randbytes(rng.randint(0, 64 << 10))
        m.put_object("artifacts", f"new/{i}", io.BytesIO(data), len(data), metadata={"i": str(i)})
    elif op == "overwrite":
        k = rng.choice(seeded)
        data = rng.randbytes(rng.randint(1, 4096))
        m.put_object(where(k), k, io.BytesIO(data), len(data))
        alive.add(k)
    elif op == "delete":
        k = rng.choice(seeded)
        m.remove_object(where(k), k)
        alive.discard(k)
    elif op == "multidelete":
        keys = [k for k in rng.sample(seeded, 20) if k.startswith("run-")]
        assert not list(m.remove_objects("ckpt", [DeleteObject(k) for k in keys]))
        alive.difference_update(keys)
    elif op == "copy":
        k = rng.choice(sorted(alive))
        m.copy_object("artifacts", f"copied/{i}", CopySource(where(k), k))
    elif op == "multipart":
        data = rng.randbytes(11 << 20)
        # A few keys in rotation: each replacement frees the content it replaces, so 500 mutations
        # stay inside the 512 MiB tmpfs (distinct keys would fill it: StorageFull, as specified).
        m.put_object("nanolm", f"raw/multipart-{i % 4}", io.BytesIO(data), len(data), part_size=5 << 20)
    counts[op] = counts.get(op, 0) + 1
common.out({"mutations": n, "by_kind": counts, "digest_after": c.digest()})
