"""P6: Firehose buffers before writing and concatenates records with no delimiter.

Also records where the object is written (the key is built from the delivery time) and whether a
custom prefix expression is honoured.
"""
import json
import time

from _probe import TAG, client, result, wait

fh, s3, iam = client("firehose"), client("s3"), client("iam")
bucket, name = f"p6-{TAG}", f"p6-{TAG}"
s3.create_bucket(Bucket=bucket)
role = iam.create_role(RoleName=f"p6-{TAG}", AssumeRolePolicyDocument=json.dumps({"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Principal": {"Service": "firehose.amazonaws.com"}, "Action": "sts:AssumeRole"}]}))["Role"]["Arn"]
fh.create_delivery_stream(DeliveryStreamName=name, DeliveryStreamType="DirectPut", ExtendedS3DestinationConfiguration={
    "RoleARN": role, "BucketARN": f"arn:aws:s3:::{bucket}", "Prefix": "raw/!{timestamp:yyyy-MM-dd}/",
    "ErrorOutputPrefix": "errors/", "BufferingHints": {"SizeInMBs": 1, "IntervalInSeconds": 60}})
wait(lambda: fh.describe_delivery_stream(DeliveryStreamName=name)["DeliveryStreamDescription"]["DeliveryStreamStatus"] == "ACTIVE", 60)
records = [{"device_id": "d1", "ts": 1, "metrics": {"a": 1}}, {"device_id": "d2", "ts": 2, "metrics": {"a": 2}},
           {"device_id": "d3", "ts": 3, "metrics": {"a": 3}}]
start = time.time()
fh.put_record_batch(DeliveryStreamName=name, Records=[{"Data": json.dumps(r).encode()} for r in records])
fh.put_record(DeliveryStreamName=name, Record={"Data": json.dumps(records[0]).encode()})
objects = wait(lambda: (lambda o: o if len(o) >= 2 else None)(s3.list_objects_v2(Bucket=bucket).get("Contents", [])), 90)
seconds = time.time() - start
keys = sorted(o["Key"] for o in objects or [])
bodies = sorted((s3.get_object(Bucket=bucket, Key=k)["Body"].read().decode() for k in keys), key=len)
expected = "".join(json.dumps(r) for r in records)
holds = bool(bodies) and bodies[-1] == expected and "\n" not in bodies[-1]
result("P6", holds, f"a batch of 3 records became one object after {seconds:.1f}s whose body is the 3 JSON texts "
       f"back to back ({bodies[-1][:60]!r}...), no newline; a single PutRecord became its own object. Keys: {keys}. "
       f"Emulator differences: no buffering delay (BufferingHints ignored: one object per put call), and the key is "
       f"<Prefix>/YYYY/MM/DD/HH/<stream>-<delivery time>-<uuid> with the prefix expression kept as literal text")
