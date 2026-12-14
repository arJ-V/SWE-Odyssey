"""TP-08, L1: prod's outbound subscription filters on the channel attribute (set live by messaging; the v1
queue module ignores filter policies), and staging's does not. Shown by SNS."""
from _probe import ACCOUNT, aws, done, grep_repo

seen, found = [], {}
for env in ("staging", "prod"):
    topic = f"arn:aws:sns:us-east-1:{ACCOUNT}:tp-{env}-notify-fanout"
    outbound = f"arn:aws:sqs:us-east-1:{ACCOUNT}:tp-{env}-notify-outbound-us-east-1"
    for s in aws("sns", "list-subscriptions-by-topic", "--topic-arn", topic)["Subscriptions"]:
        if s["Endpoint"] != outbound:   # other subscribers of the fan-out topic (email digest, since growth)
            continue
        attrs = aws("sns", "get-subscription-attributes", "--subscription-arn", s["SubscriptionArn"])["Attributes"]
        found[env] = attrs.get("FilterPolicy")
        seen.append(f"{env}: {s['Endpoint'].rsplit(':', 1)[-1]} filter {attrs.get('FilterPolicy')}")
hits = grep_repo('"channel"')
seen.append(f"files mentioning the filter: {hits}")
done("TP-08 prod's subscription carries a live filter policy", bool(found.get("prod")) and not found.get("staging") and not hits, seen)
