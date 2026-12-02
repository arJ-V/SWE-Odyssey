"""P1: a logs subscription delivers base64 of gzip of JSON with a `logEvents` array; control messages
carry no events.

A dedicated log group with one stream, a subscription filter that targets a function, three lines
written with PutLogEvents; the function stores the raw event it receives in S3. The probe also
reports the quirk found with a function's own `/aws/lambda/<fn>` group (RESULTS.md): the first
invocation of a new execution environment loses its lines when the group has a filter.
"""
import base64
import gzip
import json
import time

from _probe import client, done, function, suffix, wait

s = suffix()
src, sink, bucket, group = f"probe-p1-src-{s}", f"probe-p1-sink-{s}", f"probe-p1-{s}", f"/probe/p1-{s}"
s3, lam, logs = client("s3"), client("lambda"), client("logs")
s3.create_bucket(Bucket=bucket)
function(sink, (
    'import boto3, json, os, uuid\n'
    'def handle(event, context):\n'
    '    s3 = boto3.client("s3", endpoint_url=os.environ["AWS_ENDPOINT_URL"])\n'
    f'    s3.put_object(Bucket="{bucket}", Key="d/" + uuid.uuid4().hex, Body=json.dumps(event).encode())\n'
    '    return "ok"\n'))
arn = lam.get_function_configuration(FunctionName=sink)["FunctionArn"]
lam.add_permission(FunctionName=sink, StatementId="logs", Action="lambda:InvokeFunction", Principal="logs.amazonaws.com")
logs.create_log_group(logGroupName=group)
logs.create_log_stream(logGroupName=group, logStreamName="audit")
logs.put_subscription_filter(logGroupName=group, filterName="probe", filterPattern="", destinationArn=arn)
for i in range(3):
    logs.put_log_events(logGroupName=group, logStreamName="audit",
                        logEvents=[{"timestamp": int(time.time() * 1000), "message": "AUDIT " + json.dumps({"n": i})}])


def deliveries(prefix="AUDIT ", want=3):
    out = []
    for item in s3.list_objects_v2(Bucket=bucket).get("Contents", []):
        event = json.loads(s3.get_object(Bucket=bucket, Key=item["Key"])["Body"].read())
        out.append(json.loads(gzip.decompress(base64.b64decode(event["awslogs"]["data"]))))
    lines = [e["message"] for d in out for e in d.get("logEvents", [])]
    return out if sum(1 for line in lines if line.startswith(prefix)) >= want else None


got = wait(deliveries, 60, "three AUDIT lines to be delivered to the subscriber")
print("delivery keys:", sorted(got[0]))
print("message types:", sorted({d.get("messageType") for d in got}))
print("first logEvents:", json.dumps(got[0]["logEvents"][:2])[:400])
ok = all(d.get("messageType") == "DATA_MESSAGE" and isinstance(d.get("logEvents"), list) for d in got)
ok = ok and all({"id", "timestamp", "message"} <= set(e) for d in got for e in d["logEvents"])

# The quirk: a function's own log group with a filter loses the first invocation's lines.
function(src, 'def handle(event, context):\n    print("OWN " + str(event["n"]))\n    return "ok"\n')
own = f"/aws/lambda/{src}"
logs.create_log_group(logGroupName=own)
logs.put_subscription_filter(logGroupName=own, filterName="probe", filterPattern="", destinationArn=arn)
for i in range(3):
    lam.invoke(FunctionName=src, Payload=json.dumps({"n": i}).encode())
time.sleep(6)
stored = [e["message"].strip() for e in logs.filter_log_events(logGroupName=own)["events"] if e["message"].startswith("OWN")]
print("function's own group, three invocations, lines stored:", stored)
done(ok, "payload is awslogs.data = base64(gzip(JSON)) with messageType DATA_MESSAGE and logEvents[id, timestamp, "
         f"message]; 3 of 3 lines delivered from a dedicated group; no control message is sent by the emulator; "
         f"a function's own group with a filter kept {len(stored)} of 3 invocations' lines")
