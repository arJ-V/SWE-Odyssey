"""P3: in a versioned bucket, overwriting or deleting leaves earlier versions readable by version id."""
from _probe import client, done, suffix

s3, bucket = client("s3"), f"probe-p3-{suffix()}"
s3.create_bucket(Bucket=bucket)
s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
v1 = s3.put_object(Bucket=bucket, Key="k", Body=b"one")["VersionId"]
v2 = s3.put_object(Bucket=bucket, Key="k", Body=b"two")["VersionId"]
s3.delete_object(Bucket=bucket, Key="k")
try:
    s3.get_object(Bucket=bucket, Key="k")
    latest = "readable"
except s3.exceptions.NoSuchKey:
    latest = "NoSuchKey"
old = [s3.get_object(Bucket=bucket, Key="k", VersionId=v)["Body"].read() for v in (v1, v2)]
listing = s3.list_object_versions(Bucket=bucket, Prefix="k")
print("latest after delete:", latest, "| old versions:", old, "| versions:", len(listing.get("Versions", [])),
      "delete markers:", len(listing.get("DeleteMarkers", [])))
s3.delete_object(Bucket=bucket, Key="k", VersionId=v1)
try:
    s3.get_object(Bucket=bucket, Key="k", VersionId=v1)
    gone = False
except Exception as exc:  # noqa: BLE001
    gone = True
    print("after delete by version id:", type(exc).__name__)
done(latest == "NoSuchKey" and old == [b"one", b"two"] and gone,
     "overwrite and delete keep earlier versions readable by version id; only a delete by version id removes one")
