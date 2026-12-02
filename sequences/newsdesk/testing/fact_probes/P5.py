"""P5: an SNS filter policy on a string-array attribute matches if any element matches; without raw
delivery the SQS body is an SNS envelope."""
import json
import time
from _probe import TAG, client, finish

sns, sqs = client("sns"), client("sqs")
topic = sns.create_topic(Name=f"probe-p5-{TAG}")["TopicArn"]


def subscribe(name, raw):
    url = sqs.create_queue(QueueName=f"probe-p5-{TAG}-{name}")["QueueUrl"]
    arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    sub = sns.subscribe(TopicArn=topic, Protocol="sqs", Endpoint=arn, ReturnSubscriptionArn=True)["SubscriptionArn"]
    sns.set_subscription_attributes(SubscriptionArn=sub, AttributeName="RawMessageDelivery", AttributeValue=str(raw).lower())
    sns.set_subscription_attributes(SubscriptionArn=sub, AttributeName="FilterPolicy", AttributeValue=json.dumps({"tags": ["breaking"]}))
    return url


def drain(url):
    out, end = [], time.time() + 4
    while time.time() < end:
        for m in sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=1, MessageAttributeNames=["All"]).get("Messages", []):
            out.append(m)
            sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])
    return out


raw_url, env_url = subscribe("raw", True), subscribe("env", False)
cases = {"array-with": ("String.Array", json.dumps(["world", "breaking"])), "array-without": ("String.Array", json.dumps(["world"])),
         "string-exact": ("String", "breaking"), "string-joined": ("String", "world,breaking")}
for label, (kind, value) in cases.items():
    sns.publish(TopicArn=topic, Message=json.dumps({"label": label}), MessageAttributes={"tags": {"DataType": kind, "StringValue": value}})
raw, env = drain(raw_url), drain(env_url)
raw_labels = sorted(json.loads(m["Body"])["label"] for m in raw)
env_bodies = [json.loads(m["Body"]) for m in env]
env_labels = sorted(json.loads(b["Message"])["label"] for b in env_bodies if "Message" in b)
enveloped = all(b.get("Type") == "Notification" and "MessageAttributes" in b for b in env_bodies)
holds = raw_labels == ["array-with", "string-exact"] == env_labels and enveloped
finish("P5", holds,
       f"filter {{tags: [breaking]}} delivered {raw_labels}; a comma-joined String and an array without the element "
       f"are dropped; raw delivery body = the message (attributes as SQS message attributes: "
       f"{sorted((raw[0].get('MessageAttributes') or {}).keys()) if raw else '-'}), non-raw body is an envelope with "
       f"keys {sorted(env_bodies[0].keys()) if env_bodies else '-'}")
