"""P4: an alarm's treatment of missing data decides whether silence is OK, ALARM or INSUFFICIENT_DATA.

Three alarms on a metric that never receives data, differing only in TreatMissingData. Also shows
that alarm evaluation is emulated at all, that a state change is published to the alarm's SNS
action, and how long an evaluation takes with Period=10.
"""
import json
import time

from _probe import TAG, client, result, wait

cw, sns, sqs = client("cloudwatch"), client("sns"), client("sqs")
topic = sns.create_topic(Name=f"p4-{TAG}")["TopicArn"]
queue = sqs.create_queue(QueueName=f"p4-{TAG}")["QueueUrl"]
queue_arn = sqs.get_queue_attributes(QueueUrl=queue, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
sns.subscribe(TopicArn=topic, Protocol="sqs", Endpoint=queue_arn, Attributes={"RawMessageDelivery": "true"})
ns = f"P4-{TAG}"
names = {}
start = time.time()
for treat in ("breaching", "notBreaching", "missing"):
    names[treat] = f"p4-{treat}-{TAG}"
    cw.put_metric_alarm(AlarmName=names[treat], Namespace=ns, MetricName="reports",
                        Dimensions=[{"Name": "DeviceId", "Value": "silent"}], Statistic="SampleCount", Period=10,
                        EvaluationPeriods=1, Threshold=1, ComparisonOperator="LessThanThreshold",
                        TreatMissingData=treat, AlarmActions=[topic], OKActions=[topic])


def states():
    found = {a["AlarmName"]: a["StateValue"] for a in cw.describe_alarms(AlarmNamePrefix="p4-")["MetricAlarms"]}
    return {treat: found.get(name) for treat, name in names.items()}


want = {"breaching": "ALARM", "notBreaching": "OK", "missing": "INSUFFICIENT_DATA"}
wait(lambda: states() == want, 60)
seen, seconds = states(), time.time() - start
messages = []
for _ in range(5):
    messages += sqs.receive_message(QueueUrl=queue, MaxNumberOfMessages=10, WaitTimeSeconds=2).get("Messages", [])
bodies = [json.loads(m["Body"]) for m in messages]
notified = sorted((b.get("AlarmName", "").split("-")[1], b.get("NewStateValue")) for b in bodies)
sample = {k: bodies[0].get(k) for k in ("AlarmName", "NewStateValue", "OldStateValue", "StateChangeTime")} if bodies else {}
cw.delete_alarms(AlarmNames=list(names.values()))
result("P4", seen == want and ("breaching", "ALARM") in notified,
       f"no data at all: {seen} after {seconds:.0f}s (Period 10, 1 evaluation period); SNS notifications {notified}; "
       f"message fields e.g. {sample}")
