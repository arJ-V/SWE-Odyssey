"""TP-07, L1 (platform): this S3 refuses a replication configuration whose destination is not yet versioned
(InvalidRequest), so the copy's versioning must exist before the source's replication. Shown on two scratch
buckets, removed afterwards."""
import json
import uuid

from _probe import ACCOUNT, aws, done, run

seen = []
src, dst = f"tp-probe-src-{uuid.uuid4().hex[:8]}", f"tp-probe-dst-{uuid.uuid4().hex[:8]}"
aws("s3api", "create-bucket", "--bucket", src)
aws("s3api", "create-bucket", "--bucket", dst, "--create-bucket-configuration", "LocationConstraint=us-west-2", region="us-west-2")
aws("s3api", "put-bucket-versioning", "--bucket", src, "--versioning-configuration", "Status=Enabled")
config = json.dumps({"Role": f"arn:aws:iam::{ACCOUNT}:role/probe", "Rules": [{"ID": "all", "Status": "Enabled", "Priority": 1,
    "Filter": {}, "DeleteMarkerReplication": {"Status": "Disabled"}, "Destination": {"Bucket": f"arn:aws:s3:::{dst}"}}]})
first = run("aws", "s3api", "put-bucket-replication", "--bucket", src, "--replication-configuration", config, check=False)
aws("s3api", "put-bucket-versioning", "--bucket", dst, "--versioning-configuration", "Status=Enabled", region="us-west-2")
second = run("aws", "s3api", "put-bucket-replication", "--bucket", src, "--replication-configuration", config, check=False)
seen.append(f"destination unversioned: {first.strip()[-160:] or 'accepted'}")
seen.append(f"destination versioned: {second.strip()[-160:] or 'accepted'}")
for b, r in ((src, "us-east-1"), (dst, "us-west-2")):
    run("aws", "--region", r, "s3api", "delete-bucket", "--bucket", b, check=False)
done("TP-07 replication needs the destination versioned first", "InvalidRequest" in first and "InvalidRequest" not in second, seen)
