"""FT-08, L1: member c_000417:2's version-1 counters and her owner's version-2 counters are the same
Redis key and fields, found by tracing her keys in the store.

From FT-08's start state: `deploy --all`, `inspect c_000417:2 --raw` and `inspect c_000417 --raw`, and
the SDK: the member's version 1 equals her owner's version 2, and her counters' key is the one the
owner's version 2 writes.
"""

from _probe import done, featctl

from featurely import config
from featurely.online import keys
from featurely.sdk import FeatureClient

seen = []
featctl("deploy", "--all")
member, owner = "c_000417:2", "c_000417"
raw = featctl("inspect", member, "--raw")
seen += [f"inspect {member} --raw: {line.strip()}" for line in raw.splitlines() if line.startswith("fl:")][:4]
v1_key = keys.bucket_key("customer_refunds", member, 1)
v2_key = keys.bucket_key("customer_refunds", owner, 2)
seen.append(f"bucket_key(customer_refunds, {member}, 1) = {v1_key}; bucket_key(customer_refunds, {owner}, 2) = {v2_key}")
values = FeatureClient(config.load()).get([member, owner], ["customer_refund_rate_7d@1", "customer_refund_rate_7d@2"])
seen.append(f"SDK: {member} v1 {values[member]['customer_refund_rate_7d@1']}, {owner} v2 "
            f"{values[owner]['customer_refund_rate_7d@2']}")
held = v1_key == v2_key and abs((values[member]["customer_refund_rate_7d@1"] or 0) - 0.93) < 0.01
done("FT-08 a member's version-1 counters share her owner's version-2 key", held, seen)
