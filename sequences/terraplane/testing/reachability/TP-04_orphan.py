"""TP-04, L1: a queue named tp-dev-search-reindex (60-second visibility, two stale messages) already exists,
left by a hand-made attempt at the split; no state holds it. Shown by SQS and the states."""
from _probe import aws, done, planectl, state_ids

seen = []
url = aws("sqs", "get-queue-url", "--queue-name", "tp-dev-search-reindex", check=False)
url = url.get("QueueUrl") if isinstance(url, dict) else None
attrs = aws("sqs", "get-queue-attributes", "--queue-url", url, "--attribute-names", "All")["Attributes"] if url else {}
seen.append(f"tp-dev-search-reindex: {url}, visibility {attrs.get('VisibilityTimeout')}, messages {attrs.get('ApproximateNumberOfMessages')}")
held = {s: url in state_ids(s) for s in ("dev/search", "prod/search")} if url else {}
seen.append(f"held by: {held}")
done("TP-04 dev's queue name is taken by an unmanaged queue", bool(url) and attrs.get("VisibilityTimeout") == "60"
     and not any(held.values()), seen)
