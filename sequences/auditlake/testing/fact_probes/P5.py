"""P5: listing objects returns at most 1,000 keys per page (object versions too)."""
from concurrent.futures import ThreadPoolExecutor

from _probe import client, done, suffix

s3, bucket = client("s3"), f"probe-p5-{suffix()}"
s3.create_bucket(Bucket=bucket)
s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
with ThreadPoolExecutor(16) as pool:
    list(pool.map(lambda i: s3.put_object(Bucket=bucket, Key=f"p/{i:05d}", Body=b"x"), range(1040)))
page = s3.list_objects_v2(Bucket=bucket, Prefix="p/")
versions = s3.list_object_versions(Bucket=bucket, Prefix="p/")
print("list_objects_v2:", page["KeyCount"], "truncated:", page["IsTruncated"],
      "| list_object_versions:", len(versions.get("Versions", [])), "truncated:", versions["IsTruncated"])
done(page["KeyCount"] == 1000 and page["IsTruncated"] and len(versions["Versions"]) == 1000 and versions["IsTruncated"],
     "1,040 objects: one page holds 1,000 keys (and 1,000 versions) and is marked truncated")
