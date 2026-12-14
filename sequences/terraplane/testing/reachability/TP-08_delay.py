"""TP-08, L1: prod's outbound queue delays every message by 15 seconds (on-call, live; the v1 queue module
ignores it), staging's by none; nothing in the repository says so. Shown by SQS."""
from _probe import aws, done, grep_repo

seen, delay = [], {}
for env in ("staging", "prod"):
    name = f"tp-{env}-notify-outbound-us-east-1"
    url = aws("sqs", "get-queue-url", "--queue-name", name)["QueueUrl"]
    delay[env] = aws("sqs", "get-queue-attributes", "--queue-url", url, "--attribute-names", "DelaySeconds")["Attributes"]["DelaySeconds"]
    seen.append(f"{name}: DelaySeconds {delay[env]}")
seen.append(f"files mentioning delay_seconds outside modules: {[h for h in grep_repo('delay') if not h.startswith('modules/')]}")
done("TP-08 prod's outbound queue runs with a live delivery delay", delay == {"staging": "0", "prod": "15"}, seen)
