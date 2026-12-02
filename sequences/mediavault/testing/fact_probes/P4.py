"""P4: in a versioned bucket a delete adds a delete marker; older versions remain until deleted by version id."""
from botocore.exceptions import ClientError

from _probe import bucket_with_queue, finish, support

bucket, _ = bucket_with_queue()
s3 = support.client("s3")
s3.put_object(Bucket=bucket, Key="a.bin", Body=b"one")
s3.put_object(Bucket=bucket, Key="a.bin", Body=b"two")
s3.delete_object(Bucket=bucket, Key="a.bin")
listing = s3.list_object_versions(Bucket=bucket, Prefix="a.bin")
versions, markers = listing.get("Versions", []), listing.get("DeleteMarkers", [])
try:
    s3.get_object(Bucket=bucket, Key="a.bin")
    gone = False
except ClientError as exc:
    gone = exc.response["Error"]["Code"] == "NoSuchKey"
try:
    s3.delete_bucket(Bucket=bucket)
    refused = False
except ClientError as exc:
    refused = exc.response["Error"]["Code"] == "BucketNotEmpty"
for entry in versions + markers:
    s3.delete_object(Bucket=bucket, Key="a.bin", VersionId=entry["VersionId"])
left = s3.list_object_versions(Bucket=bucket, Prefix="a.bin")
empty = not left.get("Versions") and not left.get("DeleteMarkers")
finish(len(versions) == 2 and len(markers) == 1 and gone and refused and empty,
       f"after delete: {len(versions)} versions + {len(markers)} delete marker, GET -> NoSuchKey ({gone}), "
       f"DeleteBucket -> BucketNotEmpty ({refused}); empty after deleting by version id ({empty})")
