"""P11: LocalStack Community 4.14.0 does not copy objects to a replication destination.

A versioned source with a stored replication rule to a versioned bucket in us-west-2; one object is
put; the destination is watched for 45 seconds.
"""

import json
import time

from _probe import Checks, client, tag

s = tag()
checks = Checks()
east, west = client("s3"), client("s3", "us-west-2")
role = client("iam").create_role(RoleName=f"probe-p11-{s}", AssumeRolePolicyDocument=json.dumps({
    "Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "s3.amazonaws.com"},
                                            "Action": "sts:AssumeRole"}]}))["Role"]["Arn"]
src, dst = f"probe-p11-{s}-src", f"probe-p11-{s}-dst"
east.create_bucket(Bucket=src)
west.create_bucket(Bucket=dst, CreateBucketConfiguration={"LocationConstraint": "us-west-2"})
for client_, bucket in ((east, src), (west, dst)):
    client_.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
east.put_bucket_replication(Bucket=src, ReplicationConfiguration={"Role": role, "Rules": [{
    "ID": "all", "Status": "Enabled", "Priority": 1, "Filter": {}, "DeleteMarkerReplication": {"Status": "Disabled"},
    "Destination": {"Bucket": f"arn:aws:s3:::{dst}"}}]})
east.put_object(Bucket=src, Key="statements/0001.json", Body=b"{}")
deadline, copied = time.time() + 45, 0
while time.time() < deadline and not copied:
    copied = west.list_objects_v2(Bucket=dst).get("KeyCount", 0)
    time.sleep(3)
status = east.head_object(Bucket=src, Key="statements/0001.json").get("ReplicationStatus")
checks.expect(copied == 0, f"objects in the destination after 45 s: {copied}; source ReplicationStatus {status}")
checks.finish("no object reaches the replication destination: TP-07 grades the configuration only")
