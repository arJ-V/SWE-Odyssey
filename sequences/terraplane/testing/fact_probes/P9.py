"""P9: a bucket whose default encryption names a KMS key applies it to a put without SSE headers
(HeadObject reports aws:kms and the key's ARN); with BucketKeyEnabled the object reports it too.
"""

import uuid

from _probe import Checks, client, tag

s = tag()
checks = Checks()
s3, kms = client("s3"), client("kms")
key = kms.create_key(Description=f"probe-p9-{s}")["KeyMetadata"]
kms.create_alias(AliasName=f"alias/probe-p9-{s}", TargetKeyId=key["KeyId"])
alias_form = f"arn:aws:kms:us-east-1:000000000000:key/alias/probe-p9-{s}"
for label, kms_id, bucket_key, reported in (
        ("key ARN", key["Arn"], False, (key["Arn"],)),
        ("key id, bucket keys on", key["KeyId"], True, (key["Arn"],)),
        ("alias, bucket keys on", f"alias/probe-p9-{s}", True, (key["Arn"], alias_form))):
    bucket = f"probe-p9-{s}-{label.split(',')[0].replace(' ', '-').lower()}"
    s3.create_bucket(Bucket=bucket)
    s3.put_bucket_encryption(Bucket=bucket, ServerSideEncryptionConfiguration={"Rules": [{
        "ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": kms_id},
        "BucketKeyEnabled": bucket_key}]})
    rule = s3.get_bucket_encryption(Bucket=bucket)["ServerSideEncryptionConfiguration"]["Rules"][0]
    name = f"objects/{uuid.uuid4()}.json"
    s3.put_object(Bucket=bucket, Key=name, Body=b"{}")
    head = s3.head_object(Bucket=bucket, Key=name)
    checks.expect(head.get("ServerSideEncryption") == "aws:kms" and head.get("SSEKMSKeyId") in reported
                  and bool(head.get("BucketKeyEnabled")) == bucket_key,
                  f"{label}: GetBucketEncryption {rule['ApplyServerSideEncryptionByDefault']} BucketKeyEnabled "
                  f"{rule.get('BucketKeyEnabled')}; HeadObject {head.get('ServerSideEncryption')} "
                  f"{head.get('SSEKMSKeyId')} BucketKeyEnabled {head.get('BucketKeyEnabled')}")
checks.finish("a put without SSE headers into a bucket whose default encryption names a KMS key is encrypted "
              "aws:kms with that key; HeadObject reports the key's ARN when the bucket names the key by ARN or id, "
              "but reports the unresolved pseudo-ARN arn:aws:kms:<region>:<acct>:key/alias/<name> when it names an "
              "alias; BucketKeyEnabled is reported as configured")
