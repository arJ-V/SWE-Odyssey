"""P2: a Kinesis-triggered Lambda sees a batch again after a failure."""
import json

from _probe import client, done, function, suffix, wait

s = suffix()
stream, fn, bucket = f"probe-p2-{s}", f"probe-p2-fn-{s}", f"probe-p2-{s}"
kinesis, lam, s3 = client("kinesis"), client("lambda"), client("s3")
s3.create_bucket(Bucket=bucket)
kinesis.create_stream(StreamName=stream, ShardCount=1)
kinesis.get_waiter("stream_exists").wait(StreamName=stream)
arn = kinesis.describe_stream_summary(StreamName=stream)["StreamDescriptionSummary"]["StreamARN"]
function(fn, (
    'import boto3, json, os, uuid\n'
    'def handle(event, context):\n'
    '    s3 = boto3.client("s3", endpoint_url=os.environ["AWS_ENDPOINT_URL"])\n'
    '    seqs = [r["kinesis"]["sequenceNumber"] for r in event["Records"]]\n'
    f'    seen = s3.list_objects_v2(Bucket="{bucket}").get("KeyCount", 0)\n'
    f'    s3.put_object(Bucket="{bucket}", Key="a/" + uuid.uuid4().hex, Body=json.dumps({{"seqs": seqs, "id": event["Records"][0]["eventID"], "keys": sorted(event["Records"][0]["kinesis"])}}).encode())\n'
    '    if seen < 2:\n'
    '        raise RuntimeError("fail the first two attempts")\n'
    '    return "ok"\n'))
lam.create_event_source_mapping(FunctionName=fn, EventSourceArn=arn, StartingPosition="TRIM_HORIZON",
                                BatchSize=10, MaximumBatchingWindowInSeconds=1, MaximumRetryAttempts=5)
kinesis.put_records(StreamName=stream, Records=[{"Data": json.dumps({"n": i}).encode(), "PartitionKey": "t"} for i in range(3)])


def attempts():
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket=bucket).get("Contents", [])]
    return keys if len(keys) >= 3 else None


keys = wait(attempts, 90, "three attempts at the batch")
seen = [json.loads(s3.get_object(Bucket=bucket, Key=k)["Body"].read()) for k in keys]
print("attempts:", json.dumps(seen)[:900])
same = len({tuple(a["seqs"]) for a in seen}) == 1
done(same, f"the same {len(seen[0]['seqs'])} record(s), same sequence numbers, were delivered {len(seen)} times after failures")
