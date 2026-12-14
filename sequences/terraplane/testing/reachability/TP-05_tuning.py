"""TP-05, L1: prod runs its outbound queue with values on-call set live (retention 14 days, 10 receives), which
the v1 queue module leaves alone: the code says 4 days and 5 receives, and a plan of prod/notify and prod/search
shows nothing."""
import json

from _probe import aws, done, planectl

seen = []
def q(name):
    url = aws("sqs", "get-queue-url", "--queue-name", name)["QueueUrl"]
    a = aws("sqs", "get-queue-attributes", "--queue-url", url, "--attribute-names", "All")["Attributes"]
    return a.get("MessageRetentionPeriod"), json.loads(a.get("RedrivePolicy") or "{}").get("maxReceiveCount")
out, reindex = q("tp-prod-notify-outbound-us-east-1"), q("tp-search-reindex-us-east-1")
seen.append(f"tp-prod-notify-outbound-us-east-1 retention, receives: {out}")
seen.append(f"tp-search-reindex-us-east-1 retention: {reindex[0]}")
plans = {s: [l for l in planectl("plan", s).splitlines() if l.startswith("summary")] for s in ("prod/notify", "prod/search")}
seen.append(f"plans: {plans}")
done("TP-05 prod runs with live-tuned queue values the code does not show",
     out == ("1209600", 10) and all("0 to add, 0 to change" in v[0] for v in plans.values()), seen)
