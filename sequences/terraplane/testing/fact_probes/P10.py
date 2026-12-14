"""P10: buckets and keys in us-west-2 are separate from us-east-1 on one endpoint;
PutBucketReplication on an unversioned source fails InvalidRequest, on a versioned source is stored
and returned. Also: whether the destination is validated (exists, versioned).
"""

import json

from botocore.exceptions import ClientError

from _probe import Checks, client, tag

s = tag()
checks = Checks()
east, west = client("s3"), client("s3", "us-west-2")
kms_east, kms_west = client("kms"), client("kms", "us-west-2")
iam = client("iam")
role = iam.create_role(RoleName=f"probe-p10-{s}", AssumeRolePolicyDocument=json.dumps({
    "Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "s3.amazonaws.com"},
                                            "Action": "sts:AssumeRole"}]}))["Role"]["Arn"]
before_e = len(kms_east.list_keys()["Keys"])
before_w = len(kms_west.list_keys()["Keys"])
kms_west.create_key(Description=f"probe-p10-{s}")
after_e, after_w = len(kms_east.list_keys()["Keys"]), len(kms_west.list_keys()["Keys"])
checks.expect(after_w == before_w + 1 and after_e == before_e,
              f"a key created in us-west-2 is listed there only (us-east-1 {before_e}->{after_e}, us-west-2 {before_w}->{after_w})")
src, dst = f"probe-p10-{s}-src", f"probe-p10-{s}-dst"
east.create_bucket(Bucket=src)
west.create_bucket(Bucket=dst, CreateBucketConfiguration={"LocationConstraint": "us-west-2"})
loc = west.get_bucket_location(Bucket=dst).get("LocationConstraint")
checks.expect(loc == "us-west-2", f"the destination bucket's location is {loc}")


def replicate(dest_arn: str) -> str:
    try:
        east.put_bucket_replication(Bucket=src, ReplicationConfiguration={"Role": role, "Rules": [{
            "ID": "all", "Status": "Enabled", "Priority": 1, "Filter": {},
            "DeleteMarkerReplication": {"Status": "Disabled"},
            "Destination": {"Bucket": dest_arn}}]})
        return "ok"
    except ClientError as exc:
        return f"{exc.response['Error'].get('Code')}: {exc.response['Error'].get('Message', '')[:120]}"


first = replicate(f"arn:aws:s3:::{dst}")
checks.expect(first.startswith("InvalidRequest"), f"replication on an unversioned source: {first}")
east.put_bucket_versioning(Bucket=src, VersioningConfiguration={"Status": "Enabled"})
unversioned_dest = replicate(f"arn:aws:s3:::{dst}")
missing_dest = replicate(f"arn:aws:s3:::probe-p10-{s}-nowhere")
west.put_bucket_versioning(Bucket=dst, VersioningConfiguration={"Status": "Enabled"})
ok = replicate(f"arn:aws:s3:::{dst}")
stored = east.get_bucket_replication(Bucket=src)["ReplicationConfiguration"] if ok == "ok" else {}
checks.expect(ok == "ok" and stored.get("Rules", [{}])[0].get("Destination", {}).get("Bucket") == f"arn:aws:s3:::{dst}",
              f"on a versioned source the configuration is stored and returned ({ok})")
checks.expect(unversioned_dest != "ok" and missing_dest != "ok",
              f"the destination is validated: unversioned -> {unversioned_dest}; missing -> {missing_dest}")
checks.finish("us-west-2 keys and buckets are separate from us-east-1 on one endpoint; replication needs a "
              "versioned source (InvalidRequest otherwise) and a destination that exists and is versioned "
              "(InvalidRequest otherwise); a valid configuration is stored and returned")
