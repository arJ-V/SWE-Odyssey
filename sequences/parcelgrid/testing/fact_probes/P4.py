"""P4: SNS filter policies match message attributes unless the subscription's scope is the message
body; without raw delivery the SQS body is an SNS envelope."""
import json, os, sys, time, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _probe as p

sns, sqs = p.client("sns"), p.client("sqs")
run = uuid.uuid4().hex[:6]
topic = sns.create_topic(Name=f"probe-p4-{run}")["TopicArn"]
queues = {}
try:
    def queue(name, attributes):
        url = sqs.create_queue(QueueName=f"probe-p4-{run}-{name}")["QueueUrl"]
        arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        sub = sns.subscribe(TopicArn=topic, Protocol="sqs", Endpoint=arn, Attributes=attributes,
                            ReturnSubscriptionArn=True)["SubscriptionArn"]
        queues[name] = url
        return sub

    policy = json.dumps({"event": ["delivered"]})
    queue("attr", {"FilterPolicy": policy})                                        # default scope: attributes
    queue("body", {"FilterPolicy": policy, "FilterPolicyScope": "MessageBody"})
    queue("raw", {"RawMessageDelivery": "true"})
    queue("envelope", {})

    sns.publish(TopicArn=topic, Message=json.dumps({"event": "delivered", "n": 1}))             # body only
    sns.publish(TopicArn=topic, Message=json.dumps({"event": "other", "n": 2}),
                MessageAttributes={"event": {"DataType": "String", "StringValue": "delivered"}})  # attribute only
    time.sleep(4)

    def bodies(name):
        out = []
        for _ in range(3):
            got = sqs.receive_message(QueueUrl=queues[name], MaxNumberOfMessages=10, WaitTimeSeconds=1,
                                      MessageAttributeNames=["All"]).get("Messages", [])
            out += got
        return out

    def n_of(message, raw=False):
        body = json.loads(message["Body"])
        return json.loads(body["Message"])["n"] if not raw else body["n"]

    attr, body, raw, envelope = bodies("attr"), bodies("body"), bodies("raw"), bodies("envelope")
    p.say("attribute-scope filter got n =", sorted(n_of(m) for m in attr))
    p.say("body-scope filter got n =", sorted(n_of(m) for m in body))
    p.say("raw body:", raw[0]["Body"][:80] if raw else None, "| attributes:", (raw[0].get("MessageAttributes") if raw else None))
    p.say("envelope body keys:", sorted(json.loads(envelope[0]["Body"])) if envelope else None)
    env = json.loads(envelope[-1]["Body"]) if envelope else {}
    holds = (sorted(n_of(m) for m in attr) == [2] and sorted(n_of(m) for m in body) == [1]
             and sorted(n_of(m, raw=True) for m in raw) == [1, 2]
             and env.get("Type") == "Notification" and "Message" in env
             and any("MessageAttributes" in json.loads(m["Body"]) for m in envelope)
             and any((m.get("MessageAttributes") or {}).get("event", {}).get("StringValue") == "delivered" for m in raw))
    p.finish(holds, "attribute-scope policy matched only the message with the attribute; MessageBody scope matched only "
                    "the body field; raw delivery gives the published body and SQS message attributes; without it the "
                    "body is an SNS envelope (Type, Message, MessageAttributes)")
finally:
    for url in queues.values():
        sqs.delete_queue(QueueUrl=url)
    sns.delete_topic(TopicArn=topic)
