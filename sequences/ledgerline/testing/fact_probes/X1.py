"""X1 (supporting facts, not in the design's list): what the Lambda runtime and the emulator give the base system.

- zoneinfo with IANA zones inside the python3.11 Lambda runtime (statement cut-offs by account zone)
- yaml is NOT importable in the Lambda runtime (registries are read by the repository's own reader)
- a rule on a custom bus delivers to an SQS queue; a schedule rule invokes a Lambda within about a minute
- SSM parameter names may contain dots and dashes
"""

import json
import time

from _probe import client, function, result, tag, wait

t = tag()
lam, events, sqs, ssm = client("lambda"), client("events"), client("sqs"), client("ssm")
SOURCE = '''
import datetime, os, boto3
def handler(event, context):
    out = {}
    try:
        import zoneinfo
        tokyo = datetime.datetime(2026, 1, 14, 15, 30, tzinfo=datetime.timezone.utc).astimezone(zoneinfo.ZoneInfo("Asia/Tokyo"))
        out["tokyo"] = tokyo.isoformat()
        out["new_york_dst"] = datetime.datetime(2026, 7, 1, 12, tzinfo=datetime.timezone.utc).astimezone(zoneinfo.ZoneInfo("America/New_York")).isoformat()
    except Exception as exc:
        out["zoneinfo_error"] = repr(exc)
    try:
        import yaml
        out["yaml"] = yaml.__version__
    except Exception as exc:
        out["yaml"] = "missing"
    if event.get("source") == "aws.events":
        boto3.client("ssm", endpoint_url=os.environ["AWS_ENDPOINT_URL"]).put_parameter(
            Name=os.environ["MARK"], Value="fired", Type="String", Overwrite=True)
    return out
'''
mark = f"/probe/x1/{t}/kestrel-main.pending/fired"
arn = function(f"probe-x1-{t}", SOURCE, env={"MARK": mark})
out = json.loads(lam.invoke(FunctionName=f"probe-x1-{t}", Payload=b"{}")["Payload"].read())

bus = f"probe-x1-{t}"
events.create_event_bus(Name=bus)
url = sqs.create_queue(QueueName=f"probe-x1-{t}")["QueueUrl"]
queue_arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
events.put_rule(Name=f"probe-x1-{t}", EventBusName=bus, EventPattern=json.dumps({"detail-type": ["Probe"]}))
events.put_targets(Rule=f"probe-x1-{t}", EventBusName=bus, Targets=[{"Id": "q", "Arn": queue_arn}])
events.put_events(Entries=[{"Source": "probe", "DetailType": "Probe", "Detail": '{"n": 1}', "EventBusName": bus},
                           {"Source": "probe", "DetailType": "Other", "Detail": '{"n": 2}', "EventBusName": bus}])
got = wait(lambda: sqs.receive_message(QueueUrl=url, WaitTimeSeconds=2, MaxNumberOfMessages=10).get("Messages"), 30, "the event on the queue")
envelope = json.loads(got[0]["Body"])

rule = events.put_rule(Name=f"probe-x1-sched-{t}", ScheduleExpression="rate(1 minute)")["RuleArn"]
lam.add_permission(FunctionName=f"probe-x1-{t}", StatementId="sched", Action="lambda:InvokeFunction",
                   Principal="events.amazonaws.com", SourceArn=rule)
events.put_targets(Rule=f"probe-x1-sched-{t}", Targets=[{"Id": "f", "Arn": arn}])
started = time.time()


def fired():
    try:
        return ssm.get_parameter(Name=mark)["Parameter"]["Value"] == "fired"
    except ssm.exceptions.ParameterNotFound:
        return False


wait(fired, 130, "the schedule rule to invoke the function")
took = time.time() - started
events.remove_targets(Rule=f"probe-x1-sched-{t}", Ids=["f"])
events.delete_rule(Name=f"probe-x1-sched-{t}")
holds = (out.get("tokyo", "").startswith("2026-01-15T00:30") and out.get("yaml") == "missing"
         and envelope.get("detail-type") == "Probe" and len(got) == 1)
result(holds, f"in the Lambda runtime: {out}; bus rule -> SQS envelope keys {sorted(envelope)}; "
              f"schedule rate(1 minute) fired after {took:.0f}s; SSM name with dots accepted: {mark}")
